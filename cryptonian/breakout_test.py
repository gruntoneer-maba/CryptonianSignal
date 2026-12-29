"""Does it pay to buy a coin that jumps out of a quiet week, and to hold it for days?

The rules are docs/BREAKOUT_PROTOCOL.md, approved before any result. Reads data only. It can't place an order.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_right
from datetime import datetime, timedelta
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple

from .bars import DAY, HOUR, Bar
from .spike_history import History
from .spike_test import BOOK, FEE, IRELAND, ORDER, RISK, STEPS, Line, Path, _middle, _net, _pct, awake, by_luck, mean
from .spikes import MINUTE, at_most

WEEK = 7 * DAY
QUIET = 0.20                          # the week's highest price is at most this much above its lowest
SIZES = (0.10, 0.25)
STOPS = (0.15, 0.30)
LEAST_USD, TIMES_USUAL, LISTED = 50_000.0, 10, 30 * DAY
THIN = (10_000.0, 250_000.0)          # dollars a day in the quiet week. More is busy, less gives no signal
GROUPS = ("thin", "busy")
DELAY, LATE, REACT = 10 * MINUTE, HOUR + 10 * MINUTE, 10 * MINUTE
CHASE, PATIENCE = 0.05, HOUR
QUARTER = 0.25                        # the largest part of anyone else's trade that the order may take
LIMIT = 0.05                          # how far below the stop the order still sells
LONGEST = 14 * DAY
CHECKS = (8, 20)                      # hours in Ireland at which the stop is raised
TAIL = 15 * DAY                       # signals this close to a border could need prices from after it
LEAST_CHOSEN, LEAST_TRADES = 50, 150
Setting = Tuple[float, float, str]
SETTINGS: List[Setting] = [(b, s, g) for b in SIZES for s in STOPS for g in GROUPS]


class Signal(NamedTuple):
    coin: str
    size: float                       # the size that was asked for, not the size it had
    t: int                            # when the hour closed
    price: float
    day_usd: float                    # dollars traded a day in the quiet week

    @property
    def group(self) -> str:
        return "busy" if self.day_usd > THIN[1] else "thin"


class Result(NamedTuple):
    coin: str
    t: int
    entry: float
    bought: float
    exit: float
    reason: str
    sold: float
    net: float                        # share of the amount bought, after fees
    net_doubled: float


# Finding signals ---------------------------------------------------------------------------------------
def _usd(b: Bar) -> float:
    return b.volume * (b.high + b.low + b.close) / 3


def signal(before: Sequence[Bar], hour: Bar, listed: float) -> Optional[Tuple[float, float]]:
    """The jump of this hour out of the week before it, and the dollars a day of that week. None if it is no signal of any size."""
    if hour.start + HOUR - listed < LISTED or len({(hour.start - 1 - b.start) // DAY for b in before}) < 7:
        return None
    top, low = max(b.high for b in before), min(b.low for b in before)
    week = sum(_usd(b) for b in before)
    if top > low * (1 + QUIET) + 1e-12 or _usd(hour) < max(LEAST_USD, TIMES_USUAL * week / (WEEK / HOUR)) or week / 7 < THIN[0]:
        return None
    return hour.close / top - 1, week / 7


def find(h: History, start: int, end: int) -> List[Signal]:
    """Every signal from `start` to `end`, for each of the two sizes."""
    days = h.days()
    if not days:
        return []
    listed, told, out = min(days), {b: -math.inf for b in SIZES}, []          # type: float, Dict[float, float], List[Signal]
    first = max(start - LONGEST - WEEK, listed - listed % HOUR)
    bars: Dict[int, Bar] = {}
    for t in range(first, end, HOUR):
        b = h.bar(HOUR, t)
        if b is None:
            continue
        bars[t] = b
        close = t + HOUR
        recent = [bars[k] for k in (t - HOUR, t - 2 * HOUR, t - 3 * HOUR) if k in bars]
        if any(b.close < x.high * (1 + SIZES[0]) - 1e-12 for x in recent):     # a cheap look first
            continue
        week = [bars[k] for k in range(t - WEEK, t, HOUR) if k in bars]
        got = signal(week, b, listed) if week else None
        for size in SIZES if got else ():
            if got[0] >= size - 1e-12 and close - told[size] >= LONGEST:
                told[size] = close
                out.append(Signal(h.coin, size, close, b.close, got[1]))
    return [s for s in out if start <= s.t < end]


# Following a purchase ----------------------------------------------------------------------------------
def checks(after: float, until: float) -> List[int]:
    """Every 08:00 and 20:00 in Ireland after one moment, up to another."""
    out, day = [], datetime.fromtimestamp(after, IRELAND).replace(hour=0, minute=0, second=0, microsecond=0)
    while day.timestamp() <= until:
        out += [int(day.replace(hour=hour).timestamp()) for hour in CHECKS]
        day += timedelta(days=1)
    return [t for t in out if after < t <= until]


def take(p: Path, t: float, buy: bool, left: float, limit: Optional[float] = None, until: float = math.inf) -> Tuple[float, float, float]:
    """Fills an order after `t` from a quarter of each trade that others made in the same direction. `left` is in dollars when
    buying and in coins when selling. Gives the coins, the dollars and the time of the last part."""
    at, coins, money, last, whole = bisect_right(p.times, t), 0.0, 0.0, t, left
    while True:
        while at < len(p.rows):
            x = p.rows[at]
            if x.t > until:
                return coins, money, last
            if x.buy == buy and (limit is None or (x.price <= limit if buy else x.price >= limit)):
                part = min(QUARTER * x.size, left / x.price if buy else left)
                coins, money, last = coins + part, money + part * x.price, x.t
                left -= part * x.price if buy else part
                if left <= 1e-9 * whole:
                    return coins, money, last
            at += 1
        if p.end >= until or not p.more():
            return coins, money, last


def _away(p: Path, t: float, price: float, buy: bool) -> float:
    """The distance between a price and the middle of the market at `t`, as a share."""
    middle = _middle(p.rows, bisect_right(p.times, t))
    return max(0.0, (price / middle - 1) * (1 if buy else -1)) if middle else 0.0


def _touch(h: History, a: int, b: int, level: float, high: float) -> Tuple[Optional[int], float]:
    """The first minute from `a` to `b` whose lowest price is at or below `level`, and the highest price until then."""
    t = a
    while t < b:
        if t % HOUR == 0 and t + HOUR <= b:
            bar = h.bar(HOUR, t)
            if bar is None or bar.low > level:
                high, t = max(high, bar.high if bar else high), t + HOUR
                continue
        bar = h.bar(MINUTE, t)
        if bar:
            if bar.low <= level:
                return t, high
            high = max(high, bar.high)
        t += MINUTE
    return None, high


def _price(h: History, t: int) -> float:
    """The last price before `t`."""
    for width, back in ((MINUTE, HOUR), (HOUR, h.end)):
        for m in range(t - t % width - width, max(0, t - back), -width):
            b = h.bar(width, m)
            if b:
                return b.close
    return 0.0


def follow(h: History, t: int, stop: float, delay: int = DELAY, limit: Optional[float] = None) -> Optional[Result]:
    """Buy `delay` seconds after `t`, at `limit` or less, and leave by the rule. None if the purchase could not be filled in time."""
    start = t + delay
    p = Path(h, start - 30 * MINUTE, start + PATIENCE)
    coins, money, bought = take(p, start, True, ORDER, limit, start + PATIENCE)
    if money < ORDER * (1 - 1e-6):
        return None
    entry = money / coins
    level, high, last = entry * (1 - stop), entry, bought + LONGEST
    now, touched, forced = int(bought // MINUTE + 1) * MINUTE, None, None      # type: int, Optional[int], Optional[int]
    for c in checks(bought, last) + [int(last // MINUTE) * MINUTE]:
        touched, high = _touch(h, now, c, level, high)
        now = c
        if touched is not None or c + REACT > last:
            break
        raised, bar = max(level, high * (1 - stop)), h.bar(HOUR, c)
        if bar is None or bar.low <= raised:                    # the minutes until the new stop works matter only then
            touched, high = _touch(h, c, c + REACT, level, high)
            if touched is not None:
                break
            now = c + REACT
            if raised > level and _price(h, now) <= raised:
                forced, level = now, raised
                break
        level = raised
    return Result(h.coin, t, entry, bought, *leave(h, coins, entry, _away(p, start, entry, True), bought, last if forced is None else forced,
                                                   "TIME" if forced is None else "STOP", touched, level))


def leave(h: History, coins: float, entry: float, away: float, bought: float, moment: float, reason: str, touched: Optional[int], level: float,
          around: int = 30 * MINUTE) -> Tuple[float, str, float, float, float]:
    """Sells at the market at `moment`, or by the stop order at `level` in the minute `touched`. Gives the last five fields of a
    result. `away` is the distance between the purchase and the middle of the market."""
    if touched is None:
        q = Path(h, moment - around, moment + around)
        got, usd, sold = take(q, moment, False, coins)
    else:
        q = Path(h, touched - around, touched + around)
        moment = next((x.t for x in q.rows if max(touched, bought) <= x.t < touched + 3 * MINUTE and x.price <= level), float(touched + MINUTE))
        reason, market = "STOP", checks(moment, moment + 2 * DAY)[0] + REACT
        got, usd, sold = take(q, moment, False, coins, level * (1 - LIMIT), market)
        if got < coins * (1 - 1e-6):                            # the price fell through the limit, or too few were buying
            more, extra, later = take(q, market, False, coins - got)
            reason, got, usd, sold = "FELL THROUGH", got + more, usd + extra, later if more else sold
    if got <= 0:
        return 0.0, "HALTED", moment, -1.0, -1.0
    out = usd / coins                                           # coins that nobody bought are worth nothing
    return out, reason, sold, _net(entry, out, FEE), _net(entry * (1 + away), out * (1 - _away(q, moment, out, False)), 2 * FEE)


# Judging -----------------------------------------------------------------------------------------------
Trades = Dict[Tuple[str, int, float, int], Optional[Result]]     # (coin, time, stop, delay)


def chosen_signals(signals: Sequence[Signal], size: float, group: str, period: Tuple[int, int], day: bool = True) -> List[Signal]:
    return sorted((s for s in signals if s.size == size and s.group == group and period[0] <= s.t < period[1] and awake(s.t) == day),
                  key=lambda s: (s.t, -s.day_usd, s.coin))


def play(signals: Sequence[Signal], results: Trades, setting: Setting, period: Tuple[int, int], delay: int = DELAY, day: bool = True) -> List[Result]:
    """Every trade of this setting in this period, also when many are open at once."""
    got = (results[(s.coin, s.t, setting[1], delay)] for s in chosen_signals(signals, setting[0], setting[2], period, day))
    return [r for r in got if r is not None]


def learn(period: Tuple[int, int]) -> Tuple[int, int]:
    return period[0], period[1] - TAIL


def choose(scores: Dict[Setting, Tuple[int, Optional[float]]]) -> Optional[Setting]:
    """The highest average among settings with enough trades, or None if none made money."""
    able = [(m, s) for s, (n, m) in scores.items() if n >= LEAST_CHOSEN and m is not None and m > 0]
    return max(able)[1] if able else None


def near(s: Setting) -> List[Setting]:
    return [(SIZES[1 - SIZES.index(s[0])], s[1], s[2]), (s[0], STOPS[1 - STOPS.index(s[1])], s[2])]


def account(rows: Sequence[Result], stops: Sequence[float]) -> Tuple[int, float, float]:
    """Two trades at once at most, first come first served. How many were made, the account at the end, and its largest fall."""
    taken: List[Tuple[Result, float]] = []
    for r, stop in sorted(zip(rows, stops), key=lambda x: x[0].t):
        if sum(q.sold > r.t for q, _ in taken) < 2:
            taken.append((r, at_most(RISK, 1.0, stop, BOOK, FEE)))
    now = top = 1.0
    worst = 0.0
    for r, share in sorted(taken, key=lambda x: x[0].sold):
        now *= 1 + share * r.net
        top = max(top, now)
        worst = max(worst, 1 - now / top)
    return len(taken), now, worst


def lines(tested: Dict[str, List[Result]], chosen: Dict[str, Optional[Setting]], late: Sequence[Result], around: Dict[Setting, Optional[float]],
          bitcoin: Optional[float], at_random: Optional[float]) -> List[Line]:
    """Lines 1 to 13. `late` holds the same signals bought an hour later, `around` the averages of the neighbouring settings."""
    rows = [r for name in tested for r in tested[name]]
    nets = [r.net for r in rows]
    average, coins, total = mean(nets), {r.coin for r in rows}, sum(nets)
    won, lost = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    kept = sorted(nets)[:len(nets) - math.ceil(0.02 * len(nets))] if nets else []
    good = sum((mean([r.net for r in v]) or 0) > 0 for v in tested.values())
    per: Dict[str, float] = {}
    for r in rows:
        per[r.coin] = per.get(r.coin, 0.0) + r.net
    top = max(per.values()) / total if total > 0 else None
    luck, doubled, after, trimmed = by_luck(rows, length=4), mean([r.net_doubled for r in rows]), mean([r.net for r in late]), mean(kept)
    made, final, fall = account(rows, [chosen[name][1] for name in tested for _ in tested[name]])
    up: Callable[[Optional[float]], bool] = lambda x: x is not None and x > 0
    better: Callable[[Optional[float]], bool] = lambda x: average is not None and x is not None and average > x
    return [
        Line(1, "Number of trades", len(rows) >= LEAST_TRADES and len(coins) >= 40, "%d in %d coins" % (len(rows), len(coins)), "at least 150 in 40 coins"),
        Line(2, "Average profit per trade", average is not None and average >= 0.02, _pct(average), "at least +2.00%"),
        Line(3, "Money won divided by money lost", won > 0 and won >= 1.3 * lost, "%.2f" % (won / lost) if lost else "no losses" if won else "no trades", "at least 1.30"),
        Line(4, "Chance that luck alone did it", luck <= 0.05 / len(SETTINGS), "%.2f%%" % (100 * luck), "at most %.3f%%" % (5 / len(SETTINGS))),
        Line(5, "Costs doubled", up(doubled), _pct(doubled), "above zero"),
        Line(6, "Buying 1 hour later", up(after), _pct(after), "above zero"),
        Line(7, "Without the best 2% of trades", up(trimmed), _pct(trimmed), "above zero"),
        Line(8, "Test periods that make money", good >= 2, "%d of %d" % (good, len(tested)), "at least 2 of 3"),
        Line(9, "Largest part of the profit from one coin", top is not None and top <= 1 / 3, "no profit" if top is None else "%.0f%%" % (100 * top), "at most 33%"),
        Line(10, "Neighbouring settings that make money", bool(around) and all(up(x) for x in around.values()), "%d of %d" % (sum(up(x) for x in around.values()), len(around)), "all"),
        Line(11, "Better than holding Bitcoin over the same hours", better(bitcoin), "%s against %s" % (_pct(average), _pct(bitcoin)), "better"),
        Line(12, "Better than buying at a random time", better(at_random), "%s against %s" % (_pct(average), _pct(at_random)), "better"),
        Line(13, "The account, two trades at once", made > 0 and final > 1 and fall < 0.10, "%d trades, %+.2f%%, largest fall %.2f%%" % (made, 100 * (final - 1), 100 * fall), "higher, fall below 10%"),
    ]


def random_moments(coin: str, t: int, seed: int, count: int = 5) -> List[int]:
    """Random waking moments in the 90 days before. The same seed gives the same moments."""
    rng, out = random.Random("%d %s %d" % (seed, coin, t)), []       # type: Any, List[int]
    while len(out) < count:
        m = t - rng.randrange(HOUR, 90 * DAY)
        if awake(m):
            out.append(m)
    return out


def counts(signals: Sequence[Signal]) -> Dict[Tuple[float, str], List[int]]:
    """Daytime signals of each size and group in each test period. Looks at no price after a signal."""
    last = STEPS[-1].test[1] - TAIL
    return {(b, g): [len(chosen_signals(signals, b, g, (s.test[0], min(s.test[1], last)))) for s in STEPS] for b in SIZES for g in GROUPS}
