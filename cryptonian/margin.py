"""Margin and liquidation.

ASSUMPTIONS until the owner's account proves otherwise: maintenance margin equals the overnight
rate at all times, and positions are closed when maintenance / equity reaches the close-out ratio.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from typing import NamedTuple, Optional

from .contracts import ContractSpec


@dataclass(frozen=True)
class MarginModel:
    long_rate: float
    short_rate: float
    close_out_ratio: float = 0.66

    def rate(self, direction: int) -> float:
        return self.long_rate if direction > 0 else self.short_rate

    def stressed(self, factor: float) -> "MarginModel":
        return replace(self, long_rate=min(1.0, self.long_rate * factor),
                       short_rate=min(1.0, self.short_rate * factor))


class Leg(NamedTuple):
    spec: ContractSpec
    direction: int
    contracts: int
    mark: float
    model: MarginModel

    def maintenance(self) -> float:
        return self.model.rate(self.direction) * self.spec.notional(self.mark, self.contracts)


def margin_ratio(maintenance: float, equity: float) -> float:
    if maintenance <= 0:
        return 0.0
    return maintenance / equity if equity > 0 else float("inf")


def liquidation_price(spec: ContractSpec, direction: int, contracts: int, price: float, equity: float,
                      model: MarginModel, other_maintenance: float = 0.0) -> Optional[float]:
    """Mark price at which this position triggers close-out, all other positions held still.

    `equity` is account equity when the mark is `price`. None means no positive price triggers it.
    Solves  rate*Q*x + other = close_out * (equity + direction*Q*(x - price)).
    """
    q = contracts * spec.size
    c, rate = model.close_out_ratio, model.rate(direction)
    if margin_ratio(rate * q * price + other_maintenance, equity) >= c:
        return price
    slope = q * (rate - direction * c)
    if slope == 0:
        return None
    x = (c * (equity - direction * q * price) - other_maintenance) / slope
    return x if x > 0 and (x - price) * direction < 0 else None
