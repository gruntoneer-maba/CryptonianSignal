"""Candles. Every timestamp is UTC seconds and marks the START of the candle."""
from __future__ import annotations

from typing import List, NamedTuple, Sequence

HOUR = 3_600
DAY = 86_400


class Bar(NamedTuple):
    start: int
    open: float
    high: float
    low: float
    close: float
    volume: float


def resample(bars: Sequence[Bar], seconds: int, now: int) -> List[Bar]:
    """Combine hourly candles into UTC-aligned larger ones. Unfinished candles are left out."""
    if DAY % seconds:
        raise ValueError("timeframe must divide a day exactly")
    out: List[Bar] = []
    for b in bars:
        start = b.start - b.start % seconds
        if start + seconds > now:
            break
        if out and out[-1].start == start:
            p = out[-1]
            out[-1] = Bar(start, p.open, max(p.high, b.high), min(p.low, b.low), b.close, p.volume + b.volume)
        else:
            out.append(Bar(start, b.open, b.high, b.low, b.close, b.volume))
    return out
