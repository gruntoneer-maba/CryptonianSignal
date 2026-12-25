"""The live engine: the backtester itself, run up to this moment instead of to the end of a file.

Every hour it replays paper trading from its first day through the same code, then asks each strategy for its
decision now. So a live signal cannot differ from the backtest's signal for the same candles.
"""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from .backtest import ENTRY_ZONE, Engine, Market, Result, Trade
from .bars import HOUR
from .judge import expected_range
from .risk import OpenRisk, RiskLimits, size_position
from .strategy import Position, Strategy

ENOUGH_TO_JUDGE = 10     # live trades before a strategy can be paused for being unlike its past


class Live(Engine):
    """Paper trading of one strategy in an account of its own, exactly as in the test it passed."""

    def __init__(self, pairs: Sequence[Tuple[Market, Strategy]], equity: float, limits: RiskLimits = RiskLimits()):
        super().__init__(pairs, equity, limits, (), (1, -1), None)

    @property
    def now(self) -> int:
        return self.last + HOUR

    def run(self) -> Result:
        for t in range(self.first, self.now, HOUR):
            self._hour(t)
        for s in self.slots:
            if self.now % s.strategy.timeframe == 0:
                self._decide(s, self.now)
        return self.out

    def positions(self) -> List[Tuple[Market, Strategy, Position]]:
        return [(s.m, s.strategy, Position(s.pos.direction, s.pos.contracts, s.pos.entry, s.pos.stop, s.pos.target, s.pos.opened))
                for s in self.slots if s.pos]

    def open_risks(self) -> List[OpenRisk]:
        return self._open_risks(self.now)

    def halted(self) -> Optional[str]:
        return self.guard.blocked(self.now)


def entry_zone(reference: float, stop: float) -> Tuple[float, float]:
    width = ENTRY_ZONE * abs(reference - stop)
    return reference - width, reference + width


def out_of_character(live: Sequence[float], past: Sequence[float]) -> bool:
    """Is the average live result below the range that the strategy's own history makes likely?"""
    if len(live) < ENOUGH_TO_JUDGE or not past:
        return False
    return statistics.fmean(live) < expected_range(past, len(live), runs=1_000)[0]


class Costs(NamedTuple):
    fees: float
    slippage: float           # spread and slippage, in and out at the stop
    funding: float            # negative means you receive it
    hours: float              # how long the position was assumed to stay open

    @property
    def total(self) -> float:
        return self.fees + self.slippage + self.funding


def trade_costs(m: Market, direction: int, contracts: int, entry: float, stop: float, now: int, hours: float) -> Costs:
    """What the trade costs if it ends at the stop after `hours`, in dollars."""
    spec, costs = m.spec, m.costs
    fill, leave = costs.fill(spec, direction, entry), costs.fill(spec, -direction, stop, stop=True)
    fees = costs.fee(spec, contracts, fill) + costs.fee(spec, contracts, leave)
    slip = contracts * spec.size * (abs(fill - entry) + abs(leave - stop))
    rate, _ = m.funding.rate(now, direction)
    return Costs(fees, slip, direction * spec.notional(entry, contracts) * rate * hours, hours)


@dataclass
class Plan:
    """One trade sized for one account."""
    contracts: int
    blocked: Optional[str]
    notional: float
    leverage: float
    margin: float
    liquidation: Optional[float]
    stop_to_liquidation: Optional[float]   # distance between them, as a share of the entry price
    loss: float                            # dollars lost at the stop, costs included, funding not
    costs: Costs
    reward_to_risk: Optional[float]        # None without a fixed target


def plan(m: Market, direction: int, entry: float, stop: float, target: Optional[float], equity: float,
         open_risks: Sequence[OpenRisk], limits: RiskLimits, now: int, hours: float, blocked: Optional[str] = None) -> Plan:
    fill = m.costs.fill(m.spec, direction, entry)
    margin = m.margin_at(now)
    r = size_position(m.spec, direction, fill, stop, equity, open_risks, m.costs, margin, limits)
    blocked = blocked or (r.blocks[0] if r.blocks else None)
    n = r.contracts
    c = trade_costs(m, direction, max(n, 1), entry, stop, now, hours) if stop > 0 else Costs(0, 0, 0, hours)
    rr = None
    if n and target is not None:
        out = m.spec.round_price(target)
        win = m.spec.pnl(direction, n, fill, out) - m.costs.fee(m.spec, n, fill) - m.costs.fee(m.spec, n, out) - max(0.0, c.funding)
        rr = win / (r.loss_if_stopped + max(0.0, c.funding))
    gap = abs(r.liquidation - stop) / entry if r.liquidation else None
    return Plan(n, blocked, r.notional, r.effective_leverage, r.margin_needed, r.liquidation, gap, r.loss_if_stopped,
                c if n else c._replace(fees=0.0, slippage=0.0, funding=0.0), rr)


def typical_hold(trades: Sequence[Trade], default: float = 72.0) -> float:
    return statistics.median((t.closed - t.opened) / HOUR for t in trades) if trades else default


def history(trades: Sequence[Trade]) -> Dict[str, Any]:
    """The few figures shown next to a signal. Averages are in units of the amount risked."""
    rs = [t.r_multiple for t in trades]
    return {"trades": len(rs), "average_r": statistics.fmean(rs) if rs else None,
            "wins": sum(r > 0 for r in rs), "worst_r": min(rs) if rs else None}

