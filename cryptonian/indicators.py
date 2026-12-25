"""Small, plain indicator functions over closed candles."""
from __future__ import annotations

from typing import List, Sequence

from .bars import Bar


def sma(values: Sequence[float]) -> float:
    return sum(values) / len(values)


def atr(bars: Sequence[Bar]) -> float:
    """Average true range. The first candle only supplies the previous close."""
    if len(bars) < 2:
        raise ValueError("atr needs at least two candles")
    return sma(true_ranges(bars))


def true_ranges(bars: Sequence[Bar]) -> List[float]:
    """One value for each candle after the first."""
    return [max(b.high, a.close) - min(b.low, a.close) for a, b in zip(bars, bars[1:])]
