"""The four strategies of Phase 2, with every setting fixed before any run on real prices.

They are explained in docs/PHASE2_STRATEGIES.md. Each trades longs and shorts by the same rule turned
upside down: `side` is +1 for a long and -1 for a short.

A strategy only proposes a direction and a stop. The risk engine decides the size, or refuses.
"""
from __future__ import annotations

from itertools import product
from typing import Any, Dict, Iterator, NamedTuple, Optional, Sequence, Tuple

from .bars import DAY, HOUR, Bar
from .indicators import atr, sma
from .regime import MEMORY, latest
from .strategy import Context, Decision, stand_aside

# Fixed, never tuned. A change to one of these is a new variant.
ATR_WINDOW = 20         # candles
TRAIL_ATR = 3.0         # B and F: distance of the first and the trailing stop
FAST_SHARE = 5          # A: the fast average covers a fifth of the slow one
VOLUME_DAYS = 20        # B: usual volume is the average of this many days, at the same time of day
SWING = 20              # C: the pullback is measured from the best close of this many candles
SLOPE = 10              # C: the trend average must have moved the right way over this many candles
PULLBACK_STOP = 2.0     # C: in average ranges
PULLBACK_TARGET = 4.0   # C: in average ranges
WIDTHS = 120            # F: earlier range widths to compare with
MAX_HOLE = 2 * DAY      # a longer break makes averages meaningless

# Daily candles were dropped by the owner before any real price was used: they trade too rarely to be judged.
# Neighbouring settings sit next to each other, which validation.neighbour_share relies on.
GRIDS: Dict[str, Dict[str, Tuple[Any, ...]]] = {
    "A-trend": {"timeframe": (4 * HOUR,), "slow": (50, 100, 200), "stop_atr": (2.0, 3.0)},
    "B-breakout": {"timeframe": (4 * HOUR,), "channel": (20, 40, 80), "volume": (1.5, 2.0)},
    "C-pullback": {"timeframe": (4 * HOUR,), "trend": (50, 100, 200), "depth": (1.5, 2.5)},
    "F-squeeze": {"timeframe": (4 * HOUR,), "window": (10, 20, 40), "share": (0.1, 0.25)},
}


class Setup(NamedTuple):
    stop_distance: float
    target_distance: Optional[float]
    reason: str


class _Rule:
    """What all four share: data checks, the regime filter, and one rule for longs and shorts."""

    name = ""
    against = ""
    regimes: Tuple[str, ...] = ("trending", "ranging")

    def __init__(self, needs: int, params: Dict[str, Any]):
        self.timeframe, self.params = params["timeframe"], params
        self.lookback = max(needs, ATR_WINDOW + 1, MEMORY)

    def setup(self, bars: Sequence[Bar], side: int, width: float) -> Optional[Setup]:
        raise NotImplementedError

    def manage(self, ctx: Context, width: float) -> Decision:
        raise NotImplementedError

    def decide(self, ctx: Context) -> Decision:
        bars = ctx.bars
        if len(bars) < self.lookback:
            return stand_aside("not enough history")
        ends = [b.start + self.timeframe for b in bars]
        if max(b - a for a, b in zip(ends, ends[1:] + [ctx.now])) > MAX_HOLE:
            if ctx.position:
                return Decision("EXIT", None, None, "there is a hole in the price history", "")
            return stand_aside("there is a hole in the price history")
        width = atr(bars[-ATR_WINDOW - 1:])
        if width <= 0:
            return stand_aside("prices are not moving")
        if ctx.position:
            return self.manage(ctx, width)
        for side in (1, -1):
            found = self.setup(bars, side, width)
            if found:
                regime = latest(bars)
                if regime not in self.regimes:
                    return stand_aside("setup ignored because the market is " + regime)
                last = bars[-1].close
                target = None if found.target_distance is None else last + side * found.target_distance
                return Decision("LONG" if side > 0 else "SHORT", last - side * found.stop_distance, target,
                                found.reason, self.against)
        return stand_aside("no setup")

    def trail(self, ctx: Context, width: float, multiple: float) -> Decision:
        """Move the stop behind the best close since entry. The engine never lets it loosen."""
        p = ctx.position
        closes = [b.close for b in ctx.bars if b.start + self.timeframe > p.opened]
        if not closes:
            return stand_aside("no closed candle since entry")
        best = max(closes) if p.direction > 0 else min(closes)
        stop = best - p.direction * multiple * width
        if (ctx.bars[-1].close - stop) * p.direction <= 0:
            return Decision("EXIT", None, None, "close is beyond the trailing stop at %.6g" % stop, "")
        return Decision("HOLD", stop, None, "stop follows the best close, %.6g" % best, "")


class Trend(_Rule):
    """A. Follow a trend that two moving averages agree on."""

    name = "A-trend"
    against = "averages react late, so sideways markets cause one small loss after another"
    regimes = ("trending",)

    def __init__(self, timeframe: int, slow: int, stop_atr: float):
        super().__init__(slow, {"timeframe": timeframe, "slow": slow, "stop_atr": stop_atr})
        self.slow, self.fast, self.stop_atr = slow, slow // FAST_SHARE, stop_atr

    def setup(self, bars, side, width):
        last = bars[-1].close
        fast, slow = _average(bars, self.fast), _average(bars, self.slow)
        if (fast - slow) * side <= 0 or (last - fast) * side <= 0:
            return None
        return Setup(self.stop_atr * width, None, "close %.6g is %s its %d-candle average, which is %s the %d-candle average"
                     % (last, _over(side), self.fast, _over(side), self.slow))

    def manage(self, ctx, width):
        slow = _average(ctx.bars, self.slow)
        if (ctx.bars[-1].close - slow) * ctx.position.direction < 0:
            return Decision("EXIT", None, None, "close crossed the %d-candle average at %.6g" % (self.slow, slow), "")
        return self.trail(ctx, width, self.stop_atr)


class Breakout(_Rule):
    """B. Trade a close outside the recent range, if volume is unusually high."""

    name = "B-breakout"
    against = "most breakouts fail, and the entry is at the worst price of the recent range"

    def __init__(self, timeframe: int, channel: int, volume: float):
        super().__init__(max(channel + 1, VOLUME_DAYS * (DAY // timeframe) + 1),
                         {"timeframe": timeframe, "channel": channel, "volume": volume})
        self.channel, self.volume = channel, volume

    def setup(self, bars, side, width):
        last, edge = bars[-1], _edge(bars[-self.channel - 1:-1], side)
        if (last.close - edge) * side <= 0:
            return None
        # Some hours of the day are always busier, so compare like with like.
        same_time = [b.volume for b in bars[:-1] if b.start % DAY == last.start % DAY][-VOLUME_DAYS:]
        usual = sma(same_time) if same_time else 0.0
        if usual <= 0 or last.volume < self.volume * usual:
            return None
        return Setup(TRAIL_ATR * width, None, "close %.6g is %s the %d-candle range edge %.6g, on %.1f times the usual volume"
                     % (last.close, _over(side), self.channel, edge, last.volume / usual))

    def manage(self, ctx, width):
        return self.trail(ctx, width, TRAIL_ATR)


class Pullback(_Rule):
    """C. In an established trend, wait for a dip and join when it turns."""

    name = "C-pullback"
    against = "every trend that ends looks like a pullback first"

    def __init__(self, timeframe: int, trend: int, depth: float):
        super().__init__(max(trend + SLOPE, SWING), {"timeframe": timeframe, "trend": trend, "depth": depth})
        self.trend, self.depth = trend, depth

    def setup(self, bars, side, width):
        last, before = bars[-1], bars[-2]
        if (last.close - _edge((before,), side)) * side <= 0:
            return None  # has not turned yet
        average, earlier = _average(bars, self.trend), _average(bars[:-SLOPE], self.trend)
        if (last.close - average) * side <= 0 or (average - earlier) * side <= 0:
            return None
        closes = [b.close * side for b in bars[-SWING:]]
        best = max(closes)
        after = closes[closes.index(best) + 1:]
        dip = (best - min(after)) / width if after else 0.0
        if dip < self.depth:
            return None
        return Setup(PULLBACK_STOP * width, PULLBACK_TARGET * width,
                     "price moved %.1f average ranges against a %s and then closed %s the previous candle"
                     % (dip, "rising trend" if side > 0 else "falling trend", _over(side)))

    def manage(self, ctx, width):
        average = _average(ctx.bars, self.trend)
        if (ctx.bars[-1].close - average) * ctx.position.direction < 0:
            return Decision("EXIT", None, None, "close crossed the %d-candle average at %.6g" % (self.trend, average), "")
        return stand_aside("trend intact, waiting for the stop or the target")


class Squeeze(_Rule):
    """F. After an unusually narrow range, trade the way out of it."""

    name = "F-squeeze"
    against = "the first move out of a narrow range is often false, and the direction is a guess"

    def __init__(self, timeframe: int, window: int, share: float):
        super().__init__(WIDTHS + window + 1, {"timeframe": timeframe, "window": window, "share": share})
        self.window, self.share = window, share

    def setup(self, bars, side, width):
        last, past = bars[-1].close, bars[:-1]
        edge = _edge(past[-self.window:], side)
        if (last - edge) * side <= 0:
            return None
        now = self._range(past, len(past))
        narrower = sum(self._range(past, len(past) - i) < now for i in range(1, WIDTHS + 1)) / WIDTHS
        if narrower >= self.share:
            return None
        return Setup(TRAIL_ATR * width, None, "close %.6g left a %d-candle range that was narrow: only %.0f%% of the last %d were narrower"
                     % (last, self.window, 100 * narrower, WIDTHS))

    def _range(self, bars, end):
        w = bars[end - self.window:end]
        return _edge(w, 1) / _edge(w, -1)

    def manage(self, ctx, width):
        return self.trail(ctx, width, TRAIL_ATR)


_RULES = {r.name: r for r in (Trend, Breakout, Pullback, Squeeze)}


def build(name: str, params: Dict[str, Any]) -> _Rule:
    return _RULES[name](**params)


def variants(name: str) -> Iterator[_Rule]:
    """Every setting of one strategy, in a fixed order."""
    grid = GRIDS[name]
    for values in product(*grid.values()):
        yield build(name, dict(zip(grid, values)))


def _average(bars: Sequence[Bar], n: int) -> float:
    return sma([b.close for b in bars[-n:]])


def _edge(bars: Sequence[Bar], side: int) -> float:
    return max(b.high for b in bars) if side > 0 else min(b.low for b in bars)


def _over(side: int) -> str:
    return "above" if side > 0 else "below"
