"""A dress rehearsal on made-up prices, which contain no edge by construction.

It answers two questions before any real price is used: do the strategies run cleanly, and can each
setting trade often enough to be judged at all? The profit figures say nothing about real markets.
On average they should be a loss of about the costs. Anything clearly better would be a bug. Stops fill
about 0.02 of the planned loss too kindly here, because the made-up price moves in small jumps.
"""
from __future__ import annotations

import math
import random
from functools import lru_cache
from typing import Any, Dict, List, Sequence, Tuple

from .backtest import Market, run
from .bars import DAY, HOUR, Bar
from .config import DEFAULTS, costs_for, margin_for, proxy_terms
from .contracts import CONTRACTS
from .funding import ConstantFunding
from .strategies import variants

START = 1_514_764_800                     # 2018-01-01, only so that the dates look sensible
FIRST_PRICE = {"BTC": 50_000.0, "ETH": 2_000.0}  # round numbers, not quotes; other coins start at 50,000
DAILY_MOVE = {"BTC": 0.035}               # typical daily move, guessed
ENOUGH = (100, 40)                        # approved rule 6: trades in total, and in each direction
STEPS = 30                                # price steps inside each hour; few steps would let stops fill too kindly


def made_up_prices(coins: Sequence[str], days: int, seed: int, start: int = START, trend: float = 0.0) -> Dict[str, List[Bar]]:
    """Hourly candles from a random walk. Coins move together, and calm and wild spells alternate.

    `trend` plants an edge on purpose, to prove that a real one would be found: each day the price drifts
    by that share of a typical daily move, in a direction that flips after 10 to 30 days.
    """
    rnd = random.Random(seed)
    out: Dict[str, List[Bar]] = {c: [] for c in coins}
    price = {c: FIRST_PRICE.get(c, 50_000.0) for c in coins}
    step = {c: DAILY_MOVE.get(c, 0.05) / math.sqrt(24 * STEPS) for c in coins}
    mood, tide, turn = 0.0, 1, 0
    for h in range(days * 24):
        mood = 0.995 * mood + rnd.gauss(0, 0.05)
        wild = math.exp(mood - 0.25)
        if trend and h == turn:
            tide, turn = -tide, h + rnd.randint(10 * 24, 30 * 24)
        pull = trend * tide / math.sqrt(24 * STEPS)
        path = {c: [price[c]] for c in coins}
        for _ in range(STEPS):
            shared = rnd.gauss(0, 1)
            for c in coins:
                s = step[c] * wild
                move = s * (0.9 * shared + math.sqrt(1 - 0.81) * rnd.gauss(0, 1) + pull)
                path[c].append(path[c][-1] * math.exp(move - s * s / 2))
        for c in coins:
            p = path[c]
            volume = 100 * wild * (1 + abs(p[-1] / p[0] - 1) / step[c]) * math.exp(rnd.gauss(0, 0.4))
            out[c].append(Bar(start + h * HOUR, p[0], max(p), min(p), p[-1], volume))
            price[c] = p[-1]
    return out


@lru_cache(maxsize=1)
def _markets(days: int, seed: int) -> List[Market]:
    out = []
    for coin, bars in made_up_prices(["BTC", "ETH"], days, seed).items():
        spec, costs = proxy_terms(CONTRACTS[coin], costs_for(coin, DEFAULTS), bars[0].close)
        out.append(Market(spec, bars, costs, ConstantFunding(DEFAULTS["assumed_funding_per_hour"]),
                          margin_for(coin, DEFAULTS), "MADE UP", closures=False))
    return out


def _one(job: Tuple[str, int, int, int]) -> Dict[str, Any]:
    name, index, days, seed = job
    strategy = list(variants(name))[index]
    r = run([(m, strategy) for m in _markets(days, seed)], 50_000.0)
    longs = sum(t.direction > 0 for t in r.trades)
    shorts = len(r.trades) - longs
    return {"name": name, "index": index, "params": strategy.params, "runs": 1,
            "trades": len(r.trades), "longs": longs, "shorts": shorts,
            "enough": int(len(r.trades) >= ENOUGH[0] and min(longs, shorts) >= ENOUGH[1]),
            # gross and net results as multiples of the loss planned at entry
            "gross_r": sum(t.gross * t.r_multiple / t.net for t in r.trades if t.net), "net_r": sum(t.r_multiple for t in r.trades),
            "liquidations": r.liquidations, "halts": int(r.halted is not None)}


def rehearse(names: Sequence[str], days: int, seeds: Sequence[int], workers: int = 1) -> List[Dict[str, Any]]:
    """One row for each setting, added up over all seeds."""
    jobs = [(n, i, days, seed) for seed in seeds for n in names for i in range(len(list(variants(n))))]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor  # not available on Android
        with ProcessPoolExecutor(workers) as pool:
            done = list(pool.map(_one, jobs, chunksize=4))
    else:
        done = [_one(j) for j in jobs]
    rows: Dict[Tuple[str, int], Dict[str, Any]] = {}
    for d in done:
        row = rows.get((d["name"], d["index"]))
        if row is None:
            rows[d["name"], d["index"]] = d
        else:
            for k in d.keys() - {"name", "index", "params"}:
                row[k] += d[k]
    return [rows[k] for k in sorted(rows)]
