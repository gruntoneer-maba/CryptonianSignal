"""Everything the screens need to know at one moment, gathered in one place.

There are two kinds. The REAL scene reads the recording and never runs a strategy that is not in approved.py.
The MADE_UP scene runs every strategy on random prices, so that the screens can be tried out. They never mix.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .approved import APPROVED, Approved
from .backtest import Market, Result, Trade, run
from .bars import DAY, HOUR, Bar
from .benchmarks import SimpleTrend
from .config import DEFAULTS, costs_for, margin_for
from .contracts import CONTRACTS
from .desk import Desk, add_entry, close_entry
from .funding import ConstantFunding, RecordedFunding
from .live import Live, out_of_character
from .margin import MarginModel
from .rehearsal import made_up_prices
from .store import Store
from .strategies import GRIDS, build
from .strategy import Gate

STALE = 45 * 60                 # seconds without a quote before nothing may be acted on
PAPER_USD = 50_000.0            # the paper account of the approved test rules
REAL, MADE_UP = "REAL", "MADE_UP"


@dataclass
class Scene:
    label: str
    now: int                                       # the last full hour for decisions
    clock: int
    eurusd: Optional[float]
    snapshots: Dict[str, Dict[str, Any]]
    candles: Dict[str, Sequence[Bar]]              # hourly
    funding: Dict[str, Dict[int, float]]
    engines: Dict[str, Live] = field(default_factory=dict)
    approved: Tuple[Approved, ...] = ()
    past: Dict[str, Sequence[Trade]] = field(default_factory=dict)      # results of the test each strategy passed
    paused: Tuple[str, ...] = ()
    vetoes: Dict[str, str] = field(default_factory=dict)                # coins that may not be traded now, and why
    benchmarks: Dict[str, List[Tuple[int, float]]] = field(default_factory=dict)
    paper_since: Optional[int] = None
    journal: Optional[List[Dict[str, Any]]] = None                      # made-up entries; None means the owner's own

    def market(self, coin: str) -> Market:
        """Costs and margin for the calculator: the cautious assumptions, or what is quoted now if that is worse."""
        costs, margin = costs_for(coin, DEFAULTS), margin_for(coin, DEFAULTS)
        s = self.snapshots.get(coin) or {}
        if s.get("spread_bps"):
            costs = replace(costs, half_spread_bps=max(costs.half_spread_bps, s["spread_bps"] / 2))
        if s.get("overnight_long") and s.get("overnight_short"):
            margin = MarginModel(s["overnight_long"], s["overnight_short"], margin.close_out_ratio)
        rates = self.funding.get(coin) or {}
        latest = rates[max(rates)] if rates else None
        assumed = ConstantFunding(DEFAULTS["assumed_funding_per_hour"])
        return Market(CONTRACTS[coin], self.candles.get(coin) or (), costs, _Latest(latest, assumed), margin, self.label)


class _Latest:
    """The newest known funding rate, used as the forecast. Without one, the cautious assumption."""

    def __init__(self, rate: Optional[float], fallback: ConstantFunding):
        self._rate, self._fallback = rate, fallback

    def rate(self, hour_end: int, direction: int) -> Tuple[float, str]:
        return self._fallback.rate(hour_end, direction) if self._rate is None else (self._rate, "RECORDED")


def by_strategy(markets: Mapping[str, Market], approved: Sequence[Approved],
                past: Mapping[str, Sequence[Trade]]) -> Tuple[Dict[str, Live], Tuple[str, ...]]:
    """Replay paper trading for each strategy, each in an account of its own."""
    engines, paused = {}, []
    for a in approved:
        gate = Gate(build(a.strategy, a.params), a.since, a.directions, a.no_shorts)
        engine = Live([(markets[c], gate) for c in a.coins if markets[c].bars], PAPER_USD)
        engine.run()
        engines[a.strategy] = engine
        if out_of_character([t.r_multiple for t in engine.out.trades], [t.r_multiple for t in past.get(a.strategy, ())]):
            paused.append(a.strategy)
    return engines, tuple(paused)


def real(recording: Store, desk: Desk, clock: Optional[float] = None, approved: Sequence[Approved] = APPROVED) -> Scene:
    clock = int(time.time() if clock is None else clock)
    now = clock // HOUR * HOUR
    snapshots, candles, funding = {}, {}, {}
    for coin, spec in CONTRACTS.items():
        s = recording.latest_snapshot(spec.product_id)
        if s:
            snapshots[coin] = s
        candles[coin] = desk.candles(spec.product_id)
        funding[coin] = recording.funding(spec.product_id)
    fx = desk.get("eurusd")
    scene = Scene(REAL, now, clock, fx["rate"] if fx else None, snapshots, candles, funding, approved=tuple(approved), vetoes=_vetoes(recording, snapshots, clock))
    if approved:
        since = min(a.since for a in approved)
        assumed = ConstantFunding(DEFAULTS["assumed_funding_per_hour"])
        markets = {c: Market(CONTRACTS[c], [b for b in candles[c] if b.start < now], costs_for(c, DEFAULTS), RecordedFunding(funding[c], assumed),
                             margin_for(c, DEFAULTS), REAL, margin_changes=_margin_changes(recording, c))
                   for c in {c for a in approved for c in a.coins}}
        scene.engines, scene.paused = by_strategy(markets, approved, {})
        scene.paper_since = since
    return scene


def _vetoes(recording: Store, snapshots: Mapping[str, Mapping[str, Any]], clock: int) -> Dict[str, str]:
    """Checks that only make sense live. A changed contract stays blocked until the app has been updated for it."""
    out = {c: "STALE_DATA" for c in CONTRACTS if clock - (snapshots.get(c) or {"ts": 0})["ts"] > STALE}
    coin_of = {spec.product_id: c for c, spec in CONTRACTS.items()}
    for code, age in (("NOT_TRADABLE", DAY), ("CONTRACT_CHANGED", 14 * DAY)):
        for r in recording.db.execute("SELECT DISTINCT product FROM incidents WHERE code=? AND ts>?", (code, clock - age)):
            if r[0] in coin_of:
                out[coin_of[r[0]]] = code
    return out


def _margin_changes(recording: Store, coin: str) -> List[Tuple[int, MarginModel]]:
    """Recorded overnight margin, one entry for each change."""
    close_out, out, before = DEFAULTS["close_out_ratio"], [], None
    for r in recording.db.execute("SELECT ts, overnight_long, overnight_short FROM snapshots WHERE product_id=? AND overnight_long>0 "
                                  "AND overnight_short>0 ORDER BY ts", (CONTRACTS[coin].product_id,)):
        if (r[1], r[2]) != before:
            before = (r[1], r[2])
            out.append((r[0], MarginModel(r[1], r[2], close_out)))
    return out


# Made-up prices ------------------------------------------------------------------------------------
DEMO_COINS = ("BTC", "ETH", "SOL")
DEMO_DAYS, DEMO_TEST = 300, 220       # days in all, and how many of them play the part of the backtest
DEMO_SEED = 21                        # plain random prices: no strategy can have an edge here, and the screens say so
DEMO_EURUSD = 1.10
DEMO_MARGIN = {"SOL": MarginModel(0.40, 0.50)}
DEMO_PRICE = {"BTC": 50_000.0, "ETH": 2_000.0, "SOL": 100.0}


@lru_cache(maxsize=1)
def made_up(day: int) -> Scene:
    """`day` is the day number whose midnight the story ends on. The story is the same every day."""
    end = day * DAY
    start = end - DEMO_DAYS * DAY
    prices = made_up_prices(DEMO_COINS, DEMO_DAYS, DEMO_SEED, start=start)
    assumed = ConstantFunding(DEFAULTS["assumed_funding_per_hour"])
    markets, snapshots, candles = {}, {}, {}
    for coin in DEMO_COINS:
        spec, k = CONTRACTS[coin], DEMO_PRICE[coin] / prices[coin][0].open
        bars = [Bar(b.start, *(spec.round_price(p * k) for p in b[1:5]), round(b.volume, 1)) for b in prices[coin]]
        candles[coin] = bars
        markets[coin] = Market(spec, bars, costs_for(coin, DEFAULTS), assumed, DEMO_MARGIN.get(coin) or margin_for(coin, DEFAULTS),
                               MADE_UP, closures=False)
        snapshots[coin] = _made_up_quote(coin, bars[-1], end, markets[coin].margin)
    extras = tuple(c for c in CONTRACTS if c not in DEMO_COINS)         # only to look at: no strategy trades them
    rates = {c: 0.0000125 for c in DEMO_COINS}
    for i, (coin, bars) in enumerate(made_up_prices(extras, 60, DEMO_SEED + 1, start=end - 60 * DAY).items()):
        spec, k = CONTRACTS[coin], 5_000 * CONTRACTS[coin].tick / bars[0].open
        candles[coin] = [Bar(b.start, *(spec.round_price(p * k) for p in b[1:5]), round(b.volume, 1)) for b in bars]
        rates[coin] = ((i * 7) % 21 - 8) * 2.5e-6
        snapshots[coin] = dict(_made_up_quote(coin, candles[coin][-1], end, margin_for(coin, DEFAULTS)), funding_rate=rates[coin])
    split = start + DEMO_TEST * DAY
    chosen = tuple(Approved(name, {k: v[len(v) // 2] for k, v in grid.items()}, (1, -1), DEMO_COINS, (), split) for name, grid in GRIDS.items())
    past = {a.strategy: _test_part(markets, a, split).trades for a in chosen}
    engines, paused = by_strategy(markets, chosen, past)
    scene = Scene(MADE_UP, end, end, DEMO_EURUSD, snapshots, candles,
                  {c: {t: r for t in range(end - 14 * DAY, end + 1, HOUR)} for c, r in rates.items()},
                  engines, chosen, past, paused, benchmarks=benchmarks(markets, split), paper_since=split)
    scene.journal = _made_up_journal(scene)
    return scene


def _test_part(markets: Mapping[str, Market], a: Approved, split: int) -> Result:
    strategy = build(a.strategy, a.params)
    return run([(replace(markets[c], bars=[b for b in markets[c].bars if b.start < split]), strategy) for c in a.coins], PAPER_USD)


def _made_up_quote(coin: str, last: Bar, ts: int, margin: MarginModel) -> Dict[str, Any]:
    c = DEFAULTS[coin]
    return {"product_id": CONTRACTS[coin].product_id, "ts": ts, "last": last.close, "index_price": last.close * 0.9998, "bid": last.close,
            "ask": last.close, "spread_bps": 2 * c["half_spread_bps"], "bid_depth_25bps": 100.0, "ask_depth_25bps": 100.0,
            "open_interest": 10_000.0, "volume_24h": 20_000.0, "funding_rate": 0.0000125, "funding_time": ts,
            "overnight_long": margin.long_rate, "overnight_short": margin.short_rate, "session_open": 1}


def benchmarks(markets: Mapping[str, Market], since: int) -> Dict[str, List[Tuple[int, float]]]:
    """Cash, holding BTC, and the simple trend rule, as account values that start at 1."""
    btc = [b for b in markets["BTC"].bars if b.start >= since]
    if not btc:
        return {}
    ends = [b.start + HOUR for b in btc]
    trend = run([(markets[c], Gate(SimpleTrend(), since, (1, -1), ())) for c in ("BTC", "ETH") if c in markets], PAPER_USD)
    return {"cash": [(t, 1.0) for t in ends], "btc": [(b.start + HOUR, b.close / btc[0].open) for b in btc],
            "trend": [(t, e / PAPER_USD) for t, e in trend.equity if t > since]}


def _made_up_journal(scene: Scene) -> List[Dict[str, Any]]:
    """A trader who follows most signals, skips a few and sometimes acts on impulse."""
    desk = Desk(":memory:")
    trades = sorted((t for e in scene.engines.values() for t in e.out.trades), key=lambda t: t.opened)[-24:]
    for i, t in enumerate(trades):
        base = {"money": "paper", "coin": t.underlying, "direction": t.direction, "signal": "made-up:%d" % i, "note": None}
        if i % 6 == 5:
            add_entry(desk, dict(base, kind="skipped", emotion="unsure"), t.opened, DEMO_EURUSD, None, None)
            continue
        impulse = i % 8 == 3
        id = add_entry(desk, dict(base, kind="taken", contracts=t.contracts, entry=t.entry, stop=t.initial_stop, emotion="fomo" if impulse else "calm",
                                  signal=None if impulse else base["signal"]), t.opened, DEMO_EURUSD, PAPER_USD, None)
        close_entry(desk, id, t.exit, t.fees, -t.funding, t.closed, DEMO_EURUSD)
    out = desk.entries()
    desk.close()
    return out
