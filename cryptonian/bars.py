"""Candles. Every timestamp is UTC seconds and marks the START of the candle."""
from __future__ import annotations

from typing import NamedTuple

HOUR = 3_600
DAY = 86_400


class Bar(NamedTuple):
    start: int
    open: float
    high: float
    low: float
    close: float
    volume: float
