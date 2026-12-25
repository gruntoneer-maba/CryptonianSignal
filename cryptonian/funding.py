"""Funding on Coinbase's perpetual-style futures.

Coinbase's published method: sample the futures-to-spot premium every three minutes, average it
over the hour, divide by 24, then blend 75% of that with 25% of the previous hour's rate.
Longs pay shorts when the rate is positive.
"""
from __future__ import annotations

from typing import Dict, Iterable, Mapping, Sequence, Tuple

from .bars import HOUR, Bar
from .contracts import ContractSpec

ALPHA = 0.75


def funding_cash(spec: ContractSpec, direction: int, contracts: int, mark: float, rate: float) -> float:
    """Cash added to the account for one hour. Negative means you pay."""
    return -direction * spec.notional(mark, contracts) * rate


def hourly_premium(samples: Iterable[Tuple[float, float]]) -> float:
    basis = [(futures - spot) / spot for futures, spot in samples]
    return sum(basis) / len(basis) / 24


def next_rate(premium: float, previous: float) -> float:
    return ALPHA * premium + (1 - ALPHA) * previous


def estimate_from_closes(futures: Sequence[Bar], spot: Sequence[Bar]) -> Dict[int, float]:
    """Rough funding history from hourly closes: ONE basis sample an hour instead of twenty.

    It is a noisy estimate, not Coinbase's published rate. Keyed by the end of the hour.
    Hours with no futures candle get no rate, as Coinbase publishes none for a closed hour.
    """
    spot_close = {b.start: b.close for b in spot}
    out: Dict[int, float] = {}
    previous = 0.0
    for b in futures:
        if b.start in spot_close:
            previous = next_rate(hourly_premium([(b.close, spot_close[b.start])]), previous)
            out[b.start + HOUR] = previous
    return out


class ConstantFunding:
    """Assumed funding where no history exists: longs pay it and shorts are never paid."""

    label = "ASSUMED"

    def __init__(self, long_pays: float):
        self.long_pays = long_pays

    def rate(self, hour_end: int, direction: int) -> Tuple[float, str]:
        return (self.long_pays if direction > 0 else 0.0), self.label


class RecordedFunding:
    """Known hourly rates, with an assumption for any hour that is missing."""

    def __init__(self, rates: Mapping[int, float], fallback: ConstantFunding, label: str = "RECORDED"):
        self.rates, self.fallback, self.label = rates, fallback, label

    def rate(self, hour_end: int, direction: int) -> Tuple[float, str]:
        if hour_end in self.rates:
            return self.rates[hour_end], self.label
        return self.fallback.rate(hour_end, direction)
