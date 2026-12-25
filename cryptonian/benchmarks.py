"""What a strategy has to beat: cash, holding spot, and one simple trend rule at equal risk."""
from __future__ import annotations

from .bars import DAY
from .indicators import atr, sma
from .strategy import Context, Decision, stand_aside


class SimpleTrend:
    """Long above the moving average, out below it. The settings are fixed and must not be tuned."""

    name = "benchmark-simple-trend"

    def __init__(self, timeframe: int = DAY, window: int = 200, atr_window: int = 20, stop_atr: float = 3.0):
        self.timeframe, self.window, self.atr_window, self.stop_atr = timeframe, window, atr_window, stop_atr
        self.lookback = max(window, atr_window + 1)
        self.params = {"timeframe": timeframe, "window": window, "atr_window": atr_window, "stop_atr": stop_atr}

    def decide(self, ctx: Context) -> Decision:
        if len(ctx.bars) < self.lookback:
            return stand_aside("not enough history")
        last = ctx.bars[-1].close
        average = sma([b.close for b in ctx.bars[-self.window:]])
        if ctx.position:
            if last < average:
                return Decision("EXIT", None, None, "close is below its %d-candle average" % self.window, "")
            return stand_aside("trend intact")
        if last <= average:
            return stand_aside("no uptrend")
        stop = last - self.stop_atr * atr(ctx.bars[-self.atr_window - 1:])
        return Decision("LONG", stop, None, "close is above its %d-candle average" % self.window,
                        "moving averages lag, and lose repeatedly in a sideways market")
