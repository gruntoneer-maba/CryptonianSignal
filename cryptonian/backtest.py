"""Hour-by-hour backtester.

Order of events in each hour, always resolving doubt against the trader:
  1. strategies decide, using only candles that have closed;
  2. at the open: liquidation check, stops the price has jumped over, exits, then entries;
  3. inside the hour: liquidation, then stops, then targets. If a candle touches stop and target,
     the stop was hit first;
  4. at the hour's end: funding, mark to market, loss limits.

Coinbase publishes no mark price, so the contract's own traded high and low stand in for it.
Traded extremes reach at least as far as a smoothed mark, so this liquidates too early, not too late.
"""
from __future__ import annotations

from bisect import bisect_right
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple

from .bars import DAY, HOUR, Bar, resample
from .contracts import ContractSpec
from .costs import CostModel
from .funding import funding_cash
from .health import blocking, check_series
from .margin import Leg, MarginModel, margin_ratio
from .risk import LossGuard, OpenRisk, RiskLimits, loss_per_contract, size_position
from .sessions import in_weekly_closure
from .strategy import Position, Strategy, build_context

ENTRY_ZONE = 0.25      # skip the entry if price moved more than this share of the stop distance
HEALTH_WINDOW = DAY    # a fault in the data blocks new decisions for this long


@dataclass
class Market:
    spec: ContractSpec
    bars: Sequence[Bar]                 # hourly
    costs: CostModel
    funding: Any                        # object with rate(hour_end, direction) -> (rate, label)
    margin: MarginModel
    label: str                          # NATIVE or PROXY, carried into every report
    closures: bool = True               # False for spot data, which has no weekly closure
    reference: Optional[Sequence[Bar]] = None
    margin_changes: Sequence[Tuple[int, MarginModel]] = ()
    aux: Mapping[str, Sequence[Tuple[int, float]]] = field(default_factory=dict)

    def margin_at(self, ts: int) -> MarginModel:
        current = self.margin
        for since, model in self.margin_changes:
            if since <= ts:
                current = model
        return current


class Outage(NamedTuple):
    start: int
    end: int
    stops_work: bool = True  # False: the exchange itself is down, so resting stops cannot fill


class Signal(NamedTuple):
    time: int
    underlying: str
    strategy: str
    action: str
    reference_price: float
    stop: Optional[float]
    target: Optional[float]
    contracts: int
    loss_if_stopped: float
    effective_leverage: float
    liquidation: Optional[float]
    reason: str
    against: str
    blocked: Optional[str]


class Trade(NamedTuple):
    underlying: str
    direction: int
    contracts: int
    opened: int
    closed: int
    entry: float
    exit: float
    initial_stop: float
    gross: float
    fees: float
    funding: float
    net: float
    r_multiple: float     # net result divided by the loss planned at entry
    exit_reason: str
    reason: str


class Held(NamedTuple):
    """An open position at the end of an hour, kept for the stress tests."""
    spec: ContractSpec
    direction: int
    contracts: int
    mark: float
    margin: MarginModel
    costs: CostModel


@dataclass
class Result:
    start_equity: float
    labels: Tuple[str, ...]
    trades: List[Trade] = field(default_factory=list)
    signals: List[Signal] = field(default_factory=list)
    equity: List[Tuple[int, float]] = field(default_factory=list)
    exposure: List[Tuple[int, float, Tuple[Held, ...]]] = field(default_factory=list)
    blocks: Counter = field(default_factory=Counter)
    funding_hours: Counter = field(default_factory=Counter)
    liquidations: int = 0
    halted: Optional[int] = None


@dataclass
class _Open:
    direction: int
    contracts: int
    entry: float
    stop: float
    target: Optional[float]
    opened: int
    initial_stop: float
    planned_loss: float
    fees: float
    reason: str
    funding: float = 0.0


class _Pending(NamedTuple):
    action: str
    decided: int
    contracts: int
    reference: float
    stop: float
    target: Optional[float]
    reason: str


class _Slot:
    """One market with its strategy, position and precomputed candles."""

    def __init__(self, market: Market, strategy: Strategy):
        self.m, self.strategy = market, strategy
        self.by_start = {b.start: b for b in market.bars}
        self.starts = [b.start for b in market.bars]
        self.candles = resample(market.bars, strategy.timeframe, now=1 << 60)
        self.ends = [c.start + strategy.timeframe for c in self.candles]
        self.faults = [i.end for i in blocking(check_series(market.bars, HOUR, market.closures, market.reference))]
        self.pos: Optional[_Open] = None
        self.pending: Optional[_Pending] = None
        self.mark = market.bars[0].open

    def healthy(self, now: int) -> bool:
        """Is every candle due by now present, and has nothing been wrong lately?"""
        i = bisect_right(self.starts, now - HOUR)
        if not i:
            return False
        missing = range(self.starts[i - 1] + HOUR, now, HOUR)
        if not all(self.m.closures and in_weekly_closure(t) for t in missing):
            return False
        j = bisect_right(self.faults, now)
        return not (j and self.faults[j - 1] > now - HEALTH_WINDOW)

    def unrealised(self, price: float) -> float:
        p = self.pos
        return self.m.spec.pnl(p.direction, p.contracts, p.entry, price) if p else 0.0


def run(pairs: Sequence[Tuple[Market, Strategy]], equity: float, limits: RiskLimits = RiskLimits(),
        outages: Sequence[Outage] = (), directions: Tuple[int, ...] = (1, -1),
        force_contracts: Optional[int] = None) -> Result:
    """`force_contracts` skips position sizing. It exists only to test the liquidation model."""
    return Engine(pairs, equity, limits, outages, directions, force_contracts).run()


class Engine:
    def __init__(self, pairs, equity, limits, outages, directions, force_contracts):
        self.slots = [_Slot(m, s) for m, s in pairs]
        self.cash = float(equity)
        self.limits, self.outages, self.directions, self.force = limits, outages, directions, force_contracts
        self.first = min(s.starts[0] for s in self.slots)
        self.last = max(s.starts[-1] for s in self.slots)
        self.guard = LossGuard(limits, equity, self.first)
        self.out = Result(float(equity), tuple(sorted({m.label for m, _ in pairs})))

    def equity(self) -> float:
        return self.cash + sum(s.unrealised(s.mark) for s in self.slots)

    def run(self) -> Result:
        for t in range(self.first, self.last + HOUR, HOUR):
            self._hour(t)
        self._finish()
        return self.out

    def _hour(self, t: int) -> None:
        down = [o for o in self.outages if o.start <= t < o.end]
        stops_work = all(o.stops_work for o in down)
        if not down:
            for s in self.slots:
                if t % s.strategy.timeframe == 0:
                    self._decide(s, t)
        bars = [(s, s.by_start[t]) for s in self.slots if t in s.by_start]
        self._at_open(t, bars, stops_work, can_trade=stops_work and not down)
        self._inside(t, bars, stops_work)
        self._at_close(t + HOUR, dict((id(s), b) for s, b in bars))

    # 1. decisions -----------------------------------------------------------------------------
    def _decide(self, s: _Slot, now: int) -> None:
        count = bisect_right(s.ends, now)
        if not count:
            return
        p = s.pos
        view = Position(p.direction, p.contracts, p.entry, p.stop, p.target, p.opened) if p else None
        d = s.strategy.decide(build_context(s.strategy, s.m.spec.underlying, s.candles, count, now, view, s.m.aux))
        if d.action == "STAND_ASIDE":
            return
        if d.action == "HOLD":
            if p and d.stop is not None and (d.stop - p.stop) * p.direction > 0:
                p.stop = s.m.spec.round_price(d.stop)
            return
        if d.action == "EXIT" or (p and d.action in ("LONG", "SHORT")):
            direction = {"LONG": 1, "SHORT": -1}.get(d.action, 0)
            if p and direction != p.direction:
                s.pending = _Pending("EXIT", now, 0, s.mark, 0.0, None, d.reason)
                self._signal(s, now, d, None, None, action="EXIT")
            return
        if d.action not in ("LONG", "SHORT"):
            raise ValueError("unknown action %r" % d.action)
        direction = 1 if d.action == "LONG" else -1
        if direction not in self.directions:
            return
        sizing, blocked = self._size(s, now, direction, d.stop)
        self._signal(s, now, d, sizing, blocked)
        if blocked:
            self.out.blocks[blocked] += 1
        else:
            s.pending = _Pending(d.action, now, sizing.contracts, s.mark, s.m.spec.round_price(d.stop), d.target, d.reason)

    def _size(self, s: _Slot, now: int, direction: int, stop: Optional[float]):
        if not s.healthy(now):
            return None, "UNHEALTHY_DATA"
        limit = self.guard.blocked(now)
        if limit:
            return None, limit
        if stop is None or (s.mark - stop) * direction <= 0:
            return None, "INVALID_STOP"
        spec, stop = s.m.spec, s.m.spec.round_price(stop)
        worst = s.mark + direction * ENTRY_ZONE * abs(s.mark - stop)
        entry = s.m.costs.fill(spec, direction, worst)
        r = size_position(spec, direction, entry, stop, self.equity(), self._open_risks(now), s.m.costs,
                          s.m.margin_at(now), self.limits)
        if self.force and stop > 0:
            r.contracts, r.blocks = self.force, []
        return r, (r.blocks[0] if r.blocks else None)

    def _open_risks(self, now: int) -> List[OpenRisk]:
        out = []
        for s in self.slots:
            p, spec = s.pos, s.m.spec
            if p:
                risk = p.contracts * loss_per_contract(spec, p.direction, p.entry, p.stop, s.m.costs)
                notional = spec.notional(s.mark, p.contracts)
                out.append(OpenRisk(spec.underlying, p.direction, risk, notional,
                                    s.m.margin_at(now).rate(p.direction) * notional))
            elif s.pending and s.pending.action != "EXIT":  # accepted this hour, not filled yet
                q, d = s.pending, 1 if s.pending.action == "LONG" else -1
                risk = q.contracts * loss_per_contract(spec, d, q.reference, q.stop, s.m.costs)
                notional = spec.notional(q.reference, q.contracts)
                out.append(OpenRisk(spec.underlying, d, risk, notional, s.m.margin_at(now).rate(d) * notional))
        return out

    def _signal(self, s: _Slot, now, d, sizing, blocked, action=None) -> None:
        self.out.signals.append(Signal(
            now, s.m.spec.underlying, s.strategy.name, action or d.action, s.mark, d.stop, d.target,
            sizing.contracts if sizing else 0, sizing.loss_if_stopped if sizing else 0.0,
            sizing.effective_leverage if sizing else 0.0, sizing.liquidation if sizing else None,
            d.reason, d.against, blocked))

    # 2. the open ------------------------------------------------------------------------------
    def _at_open(self, t: int, bars, stops_work: bool, can_trade: bool) -> None:
        for s, b in bars:
            s.mark = b.open
        self._check_liquidation(t, {id(s): b.open for s, b in bars}, {id(s): b.open for s, b in bars})
        for s, b in bars:
            p = s.pos
            if p and stops_work and (b.open - p.stop) * p.direction <= 0:
                self._close(s, t, b.open, "STOP_GAP", stop=True)
        if not can_trade:
            return
        for s, b in bars:
            q, s.pending = s.pending, None
            if q is None:
                continue
            if q.action == "EXIT":
                if s.pos:
                    self._close(s, t, b.open, "HALT" if q.reason == "DRAWDOWN_HALT" else "SIGNAL")
                continue
            direction = 1 if q.action == "LONG" else -1
            if t > q.decided + s.strategy.timeframe:
                self.out.blocks["SIGNAL_EXPIRED"] += 1
            elif self.guard.blocked(t):
                self.out.blocks[self.guard.blocked(t)] += 1
            elif abs(b.open - q.reference) > ENTRY_ZONE * abs(q.reference - q.stop):
                self.out.blocks["ENTRY_ZONE_MISSED"] += 1
            else:
                fill = s.m.costs.fill(s.m.spec, direction, b.open)
                fee = s.m.costs.fee(s.m.spec, q.contracts, fill)
                planned = q.contracts * loss_per_contract(s.m.spec, direction, fill, q.stop, s.m.costs)
                self.cash -= fee
                s.pos = _Open(direction, q.contracts, fill, q.stop, q.target, t, q.stop, planned, fee, q.reason)

    # 3. inside the hour -----------------------------------------------------------------------
    def _inside(self, t: int, bars, stops_work: bool) -> None:
        # The worst price each position lives through: its adverse extreme, or its stop if nearer.
        worst: Dict[int, float] = {}
        fills: Dict[int, float] = {}
        for s, b in bars:
            p = s.pos
            if p:
                extreme = b.low if p.direction > 0 else b.high
                fills[id(s)] = extreme
                hit = stops_work and (extreme - p.stop) * p.direction <= 0
                worst[id(s)] = p.stop if hit else extreme
        self._check_liquidation(t + HOUR, worst, fills)
        for s, b in bars:
            p = s.pos
            if not p or not stops_work:
                continue
            if (fills[id(s)] - p.stop) * p.direction <= 0:
                self._close(s, t + HOUR, p.stop, "STOP", stop=True)
            elif p.target is not None and ((b.high if p.direction > 0 else b.low) - p.target) * p.direction > 0:
                self._close(s, t + HOUR, p.target, "TARGET", limit=True)

    def _check_liquidation(self, t: int, prices: Dict[int, float], fills: Dict[int, float]) -> None:
        held = [s for s in self.slots if s.pos]
        if not held:
            return
        equity = self.cash + sum(s.unrealised(prices.get(id(s), s.mark)) for s in held)
        for s in held:
            model = s.m.margin_at(t)
            total = sum(Leg(h.m.spec, h.pos.direction, h.pos.contracts, prices.get(id(h), h.mark),
                            h.m.margin_at(t)).maintenance() for h in held)
            if margin_ratio(total, equity) >= model.close_out_ratio:
                for h in held:
                    self._close(h, t, fills.get(id(h), h.mark), "LIQUIDATION", stop=True)
                self.out.liquidations += 1
                return

    # 4. the end of the hour -------------------------------------------------------------------
    def _at_close(self, end: int, bars: Dict[int, Bar]) -> None:
        for s in self.slots:
            b = bars.get(id(s))
            if b:
                s.mark = b.close
            if s.pos and (b or not (s.m.closures and in_weekly_closure(end - HOUR))):
                rate, label = s.m.funding.rate(end, s.pos.direction)
                cash = funding_cash(s.m.spec, s.pos.direction, s.pos.contracts, s.mark, rate)
                if cash < 0:
                    cash *= s.m.costs.multiplier  # doubled costs double what you pay, never what you receive
                s.pos.funding += cash
                self.cash += cash
                self.out.funding_hours[label] += 1
        equity = self.equity()
        self.out.equity.append((end, equity))
        held = tuple(Held(s.m.spec, s.pos.direction, s.pos.contracts, s.mark, s.m.margin_at(end), s.m.costs)
                     for s in self.slots if s.pos)
        if held:
            self.out.exposure.append((end, equity, held))
        if self.guard.update(end, equity) == "DRAWDOWN_HALT":
            self.out.halted = end
            for s in self.slots:
                s.pending = _Pending("EXIT", end, 0, s.mark, 0.0, None, "DRAWDOWN_HALT") if s.pos else None

    def _close(self, s: _Slot, t: int, price: float, why: str, stop: bool = False, limit: bool = False) -> None:
        p, spec, costs = s.pos, s.m.spec, s.m.costs
        exit = spec.round_price(price) if limit else costs.fill(spec, -p.direction, price, stop=stop)
        gross = spec.pnl(p.direction, p.contracts, p.entry, exit)
        fee = costs.fee(spec, p.contracts, exit)
        if why == "LIQUIDATION":
            fee += costs.liquidation_fee(spec, p.contracts, exit)
        self.cash += gross - fee
        fees = p.fees + fee
        net = gross - fees + p.funding
        self.out.trades.append(Trade(
            spec.underlying, p.direction, p.contracts, p.opened, t, p.entry, exit, p.initial_stop, gross, fees,
            p.funding, net, net / p.planned_loss if p.planned_loss > 0 else 0.0, why, p.reason))
        s.pos = None

    def _finish(self) -> None:
        end = self.last + HOUR
        for s in self.slots:
            if s.pos:
                self._close(s, end, s.mark, "END_OF_DATA")
        if self.out.equity:
            self.out.equity[-1] = (end, self.cash)
