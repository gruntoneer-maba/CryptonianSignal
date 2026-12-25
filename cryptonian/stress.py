"""What happens when the market does something the history did not."""
from __future__ import annotations

from typing import Any, List, NamedTuple, Sequence, Tuple

from .backtest import Result
from .margin import Leg, margin_ratio
from .risk import CORE_GAP, assumed_gap


class GapRow(NamedTuple):
    gap: float
    worst_loss: float    # share of equity lost by a gap at the worst hour of the test
    worst_time: int
    hours_held: int
    liquidations: int    # hours at which the gap would have forced a liquidation
    below_zero: int      # hours at which it would have left the account owing money


def gap_table(result: Result, gaps: Sequence[float] = (0.10, 0.20, 0.30)) -> List[GapRow]:
    """Hit EVERY hour with an open position with an instant gap, against every position at once.

    `gap` is for BTC and ETH. Smaller coins get five thirds of it, so 30% becomes 50%.
    Stops are assumed useless: they fill at the far side of the gap.
    """
    rows = []
    for gap in gaps:
        worst, when, liquidated, below = 0.0, 0, 0, 0
        for ts, equity, held in result.exposure:
            if equity <= 0:
                continue
            after, maintenance = equity, 0.0
            for h in held:
                price = h.mark * (1 - h.direction * gap * assumed_gap(h.spec.underlying) / CORE_GAP)
                after += h.spec.pnl(h.direction, h.contracts, h.mark, price)
                maintenance += Leg(h.spec, h.direction, h.contracts, price, h.margin).maintenance()
            loss = 1 - after / equity
            if loss > worst:
                worst, when = loss, ts
            liquidated += margin_ratio(maintenance, after) >= min(h.margin.close_out_ratio for h in held)
            below += after < 0
        rows.append(GapRow(gap, worst, when, len(result.exposure), liquidated, below))
    return rows


class SpikedFunding:
    """Wraps a funding source. During the spike, whichever side you hold pays `rate` every hour."""

    def __init__(self, base: Any, start: int, end: int, rate: float):
        self.base, self.start, self.end, self.spike = base, start, end, rate

    def rate(self, hour_end: int, direction: int) -> Tuple[float, str]:
        if self.start <= hour_end < self.end:
            return self.spike * direction, "SPIKE"
        return self.base.rate(hour_end, direction)
