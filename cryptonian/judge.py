"""The 16 approved pass or fail checks of docs/PHASE2_PROTOCOL.md, as plain functions.

They only read finished runs, so nothing here can influence a result.
"""
from __future__ import annotations

import math
import random
import statistics
from dataclasses import dataclass
from typing import Dict, List, NamedTuple, Optional, Sequence, Tuple

from .backtest import Result
from .metrics import daily_returns, drawdown, probability_of_ruin, sharpe, trade_returns
from .stress import gap_table
from .validation import deflated_sharpe

LIMITS = {
    "gap": 0.30, "gap_loss": 0.10, "expectancy_r": 0.10, "profit_factor": 1.2, "trades": 100, "per_direction": 40,
    "deflated_sharpe": 0.95, "drawdown": 0.10, "ruin": 0.05, "ruin_trades": 100, "neighbours": 0.70,
    "good_years": 0.60, "best_year": 0.50, "good_coins": 0.60, "best_coin": 1 / 3,
    "outages": 50, "outage_hours": 4, "spike_rate": 0.001, "spike_hours": 24}

# How line 7 estimates what luck alone could reach. "published" uses the spread between the attempts, as in the
# paper. "no edge" assumes that every attempt is worthless and only the length of the test creates a spread.
LUCK = "no edge"        # chosen by the owner on 25 December 2026, before any real price was used


class Check(NamedTuple):
    rule: int
    name: str
    passed: bool
    found: str
    needed: str


@dataclass(frozen=True)
class Evidence:
    """Everything lines 1 to 12 look at, for one strategy on one set of coins."""
    runs: List[Result]                          # one for each test year, normal costs
    doubled: List[Result]                       # the same years and settings at doubled costs
    trial_sharpes: List[float]                  # daily Sharpe of every setting of every strategy
    trials: int
    benchmarks: Dict[str, Optional[float]]      # annual Sharpe over the same years
    neighbours: float                           # share of neighbouring settings that made money
    directions: Tuple[int, ...] = (1, -1)       # the ones that are to be used


def net(runs: Sequence[Result]) -> float:
    return sum(t.net for r in runs for t in r.trades)


def r_multiples(runs: Sequence[Result]) -> List[float]:
    return [t.r_multiple for r in runs for t in r.trades]


def returns(runs: Sequence[Result]) -> List[float]:
    """Daily returns of all years in a row."""
    return [x for r in runs for x in daily_returns(r.start_equity, r.equity)]


def joined_equity(runs: Sequence[Result]) -> List[float]:
    """One account value through all years. Each year starts where the last one ended."""
    out, scale = [1.0], 1.0
    for r in runs:
        out += [scale * e / r.start_equity for _, e in r.equity]
        scale = out[-1]
    return out


def daily_sharpe(values: Sequence[float]) -> float:
    sd = statistics.pstdev(values) if len(values) > 1 else 0.0
    return statistics.fmean(values) / sd if sd > 0 else 0.0


def deflated(values: Sequence[float], trial_sharpes: Sequence[float], trials: int, luck: Optional[str] = None) -> float:
    """Probability that the Sharpe ratio is real, after allowing for every attempt."""
    sd = statistics.pstdev(values) if len(values) > 1 else 0.0
    if sd <= 0:
        return 0.0
    mean = statistics.fmean(values)
    skew = statistics.fmean([((v - mean) / sd) ** 3 for v in values])
    kurtosis = statistics.fmean([((v - mean) / sd) ** 4 for v in values])
    if (luck or LUCK) == "no edge":
        spread = 1 / (len(values) - 1)
    else:
        spread = statistics.variance(trial_sharpes) if len(trial_sharpes) > 1 else 0.0
    return deflated_sharpe(mean / sd, len(values), skew, kurtosis, trials, spread)


def lines_1_to_12(e: Evidence) -> List[Check]:
    lim, rs, daily = LIMITS, r_multiples(e.runs), returns(e.runs)
    nets = [t.net for r in e.runs for t in r.trades]
    out: List[Check] = []

    def add(name: str, passed: bool, found: str, needed: str) -> None:
        out.append(Check(len(out) + 1, name, bool(passed), found, needed))

    liquidations = sum(r.liquidations for r in list(e.runs) + list(e.doubled))
    add("Simulated liquidations", liquidations == 0, "%d" % liquidations, "0")

    gaps = [gap_table(r, (lim["gap"],))[0] for r in e.runs]
    worst, forced = max((g.worst_loss for g in gaps), default=0.0), sum(g.liquidations for g in gaps)
    add("Sudden gap at the worst hour", worst <= lim["gap_loss"] and forced == 0,
        "loses %.1f%%, %d liquidations" % (100 * worst, forced), "at most 10%, 0 liquidations")

    normal, double = _growth(e.runs), _growth(e.doubled)
    add("Net return, normal and doubled costs", normal > 0 and double > 0,
        "%+.1f%% and %+.1f%%" % (100 * normal, 100 * double), "both above 0")

    expectancy = statistics.fmean(rs) if rs else 0.0
    add("Average result for each trade", expectancy >= lim["expectancy_r"], "%+.2f of the risk" % expectancy, "at least +0.10")

    gains, losses = sum(n for n in nets if n > 0), -sum(n for n in nets if n < 0)
    factor = gains / losses if losses > 0 else (math.inf if gains > 0 else 0.0)
    add("Profit factor", factor >= lim["profit_factor"], "%.2f" % factor, "at least 1.2")

    count = {d: sum(t.direction == d for r in e.runs for t in r.trades) for d in (1, -1)}
    add("Number of trades", len(rs) >= lim["trades"] and all(count[d] >= lim["per_direction"] for d in e.directions),
        "%d: %d long, %d short" % (len(rs), count[1], count[-1]), "at least 100, and 40 in each direction used")

    chance = deflated(daily, e.trial_sharpes, e.trials)
    add("Deflated Sharpe, %d attempts" % e.trials, chance >= lim["deflated_sharpe"], "%.0f%%" % (100 * chance), "at least 95%")

    mine = sharpe(daily)
    add("Sharpe against the benchmarks", mine is not None and all(b is not None and mine > b for b in e.benchmarks.values()),
        "%s against %s" % (_num(mine), ", ".join("%s %s" % (k, _num(v)) for k, v in e.benchmarks.items())), "above all")

    fall = drawdown(joined_equity(e.runs))
    add("Largest drawdown", fall < lim["drawdown"] and not any(r.halted for r in e.runs), "%.1f%%" % (100 * fall), "below 10%")

    ruin = probability_of_ruin([x for r in e.runs for x in trade_returns(r)], horizon=int(lim["ruin_trades"]), ruin=lim["drawdown"])
    add("Chance of a 10% drawdown in 100 trades", ruin is not None and ruin <= lim["ruin"],
        "unknown" if ruin is None else "%.1f%%" % (100 * ruin), "at most 5%")

    add("Neighbouring settings that make money", e.neighbours >= lim["neighbours"], "%.0f%%" % (100 * e.neighbours), "at least 70%")

    years = [_growth([r]) for r in e.runs]
    good, best = sum(y > 0 for y in years) / len(years), _largest_share(years)
    add("Spread over the years", good >= lim["good_years"] and best <= lim["best_year"],
        "%.0f%% of years profitable, best year gives %s" % (100 * good, _share(best)), "at least 60%, best at most half")
    return out


def line_13(runs: Sequence[Result], coins: Sequence[str]) -> Check:
    by = {c: sum(t.net for r in runs for t in r.trades if t.underlying == c) for c in coins}
    good, best = sum(v > 0 for v in by.values()) / len(by), _largest_share(list(by.values()))
    passed = by.get("BTC", 0) > 0 and by.get("ETH", 0) > 0 and good >= LIMITS["good_coins"] and best <= LIMITS["best_coin"] + 1e-9
    return Check(13, "Spread over the coins", passed,
                 "%d of %d coins profitable, best coin gives %s" % (sum(v > 0 for v in by.values()), len(by), _share(best)),
                 "BTC, ETH and 60% of coins above 0, best at most a third")


def line_14(stressed: Sequence[Result]) -> Check:
    growth, liquidations = _growth(stressed), sum(r.liquidations for r in stressed)
    return Check(14, "Outages and funding spikes", growth > 0 and liquidations == 0,
                 "%+.1f%%, %d liquidations" % (100 * growth, liquidations), "above 0, 0 liquidations")


def expected_range(past: Sequence[float], trades: int, seed: int = 13, runs: int = 4_000, block: int = 20) -> Tuple[float, float]:
    """The middle 90% of average results that `trades` draws from the past would give.

    Draws runs of 20 neighbouring trades, because trades of one spell, in coins that move together, win
    or lose together. Drawing them one by one would make the range look much narrower than it is.
    """
    rnd, n = random.Random(seed), len(past)
    ring, means = list(past) * (2 + block // n), []
    for _ in range(runs):
        total, left = 0.0, trades
        while left > 0:
            at, size = rnd.randrange(n), min(block, left)
            total += sum(ring[at:at + size])
            left -= size
        means.append(total / trades)
    means.sort()
    return means[int(0.05 * runs)], means[int(0.95 * runs) - 1]


def line_15(confirmation: Result, past: Sequence[float]) -> Check:
    rs = r_multiples([confirmation])
    name, needed = "Confirmation on the futures", "above 0 and inside the expected range"
    if not rs or not past:
        return Check(15, name, False, "no trades", needed)
    low, high = expected_range(past, len(rs))
    mean = statistics.fmean(rs)
    return Check(15, name, _growth([confirmation]) > 0 and low <= mean <= high and confirmation.liquidations == 0,
                 "%+.2f over %d trades, expected %+.2f to %+.2f" % (mean, len(rs), low, high), needed)


def line_16(holdout: Result, past: Sequence[float]) -> Check:
    rs = r_multiples([holdout])
    name, needed = "Holdout, opened once", "no liquidation, not below the expected range"
    if not rs or not past:
        return Check(16, name, False, "no trades", needed)
    low, _ = expected_range(past, len(rs))
    mean = statistics.fmean(rs)
    return Check(16, name, mean >= low and holdout.liquidations == 0,
                 "%+.2f over %d trades, lowest expected %+.2f, %d liquidations" % (mean, len(rs), low, holdout.liquidations), needed)


def _growth(runs: Sequence[Result]) -> float:
    return joined_equity(runs)[-1] - 1


def _largest_share(parts: Sequence[float]) -> float:
    """Share of the total that the largest part supplies. Infinite if there is no total profit."""
    total = sum(parts)
    return max(parts) / total if total > 0 else math.inf


def _share(x: float) -> str:
    return "no profit" if math.isinf(x) else "%.0f%%" % (100 * x)


def _num(x: Optional[float]) -> str:
    return "none" if x is None else "%.2f" % x
