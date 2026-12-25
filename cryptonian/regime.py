"""Market regime from closed candles: trending, ranging, stressed or unknown.

The settings were fixed before any strategy was tested. They describe conditions, not trades.
"""
from __future__ import annotations

from typing import List, Sequence

from .bars import Bar
from .indicators import atr

EFFICIENCY_WINDOW = 30      # candles
TREND_EFFICIENCY = 0.3      # net move divided by the total path walked
ATR_WINDOW = 14
HISTORY = 180               # candles of volatility to compare with
STRESS_PERCENTILE = 0.95


def classify(bars: Sequence[Bar]) -> List[str]:
    """One label per candle, each using only that candle and earlier ones."""
    vol: List[float] = []
    labels: List[str] = []
    for i, b in enumerate(bars):
        vol.append(atr(bars[i - ATR_WINDOW:i + 1]) / b.close if i >= ATR_WINDOW else -1.0)
        past = [v for v in vol[max(0, i - HISTORY):i] if v >= 0]
        if i < EFFICIENCY_WINDOW or len(past) < ATR_WINDOW:
            labels.append("unknown")
        elif sum(v < vol[i] for v in past) / len(past) >= STRESS_PERCENTILE and vol[i] > 1.5 * sorted(past)[len(past) // 2]:
            labels.append("stressed")
        else:
            w = [x.close for x in bars[i - EFFICIENCY_WINDOW:i + 1]]
            path = sum(abs(y - x) for x, y in zip(w, w[1:]))
            labels.append("trending" if path and abs(w[-1] - w[0]) / path >= TREND_EFFICIENCY else "ranging")
    return labels
