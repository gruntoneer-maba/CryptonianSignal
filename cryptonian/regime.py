"""Market regime from closed candles: trending, ranging, stressed or unknown.

The settings were fixed before any strategy was tested. They describe conditions, not trades.
"""
from __future__ import annotations

from typing import List, Sequence

from .bars import Bar
from .indicators import sma, true_ranges

EFFICIENCY_WINDOW = 30      # candles
TREND_EFFICIENCY = 0.3      # net move divided by the total path walked
ATR_WINDOW = 14
HISTORY = 180               # candles of volatility to compare with
STRESS_PERCENTILE = 0.95
MEMORY = HISTORY + ATR_WINDOW + 1   # candles after which older ones no longer matter


def classify(bars: Sequence[Bar], only_last: bool = False) -> List[str]:
    """One label per candle, each using only that candle and earlier ones."""
    vol: List[float] = []
    ranges = true_ranges(bars)      # ranges[i - 1] belongs to candle i
    labels: List[str] = []
    for i, b in enumerate(bars):
        vol.append(sma(ranges[i - ATR_WINDOW:i]) / b.close if i >= ATR_WINDOW else -1.0)
        if only_last and i < len(bars) - 1:
            continue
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


def latest(bars: Sequence[Bar]) -> str:
    """The label of the last candle only. The same answer as classify(bars)[-1], many times faster."""
    return classify(bars[-MEMORY:], only_last=True)[-1]
