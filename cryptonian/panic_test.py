"""Does it pay to buy a heavily traded coin after a crash, once the selling has dried up?

The rules are docs/PANIC_PROTOCOL.md, approved before any crash was counted. Reads data only. It can't place an order.
"""
from __future__ import annotations

import math
from typing import Any, Callable, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from .bars import DAY, HOUR, Bar
from .breakout_test import _away, _touch, _usd, leave, take
from .spike_history import History
from .spike_test import BOOK, FEE, ORDER, RISK, Line, Path, Step, _net, _pct, awake, by_luck, mean, utc
from .spikes import MINUTE, at_most

WEEK = 7 * DAY
SIZES = (0.15, 0.25)
HOLDS = (DAY, 5 * DAY)
LEAST_USD, TIMES_USUAL, NORMAL = 5e6, 3, 30      # dollars a day, times that, and the days before the crash that count as normal
WAIT, CALM, SPAN, QUIETER = 48 * HOUR, 6, 3, 0.25
BACK, UNDER, CHASE = 0.5, 0.03, 0.03
DELAY, LATE, PATIENCE = 10 * MINUTE, HOUR + 10 * MINUTE, HOUR
REPEAT = 5 * DAY
TAIL = 8 * DAY                                   # signals this close to a border could need prices from after it
LEAST_CHOSEN, LEAST_WEEKS, LEAST_TRADES, LEAST_COINS = 15, 60, 100, 30
TRIED = 24                                       # settings tried on spot: 12 for spikes, 8 for breakouts, 4 here
AROUND = 5 * MINUTE                              # trades read before and after a sale. These coins trade all the time
Setting = Tuple[float, int]
SETTINGS: List[Setting] = [(b, h) for b in SIZES for h in HOLDS]
STEPS = [Step("2022", (utc(2020, 2), utc(2022)), (utc(2022), utc(2023))),
         Step("2023", (utc(2020, 2), utc(2023)), (utc(2023), utc(2024))),
         Step("2024", (utc(2021), utc(2024)), (utc(2024), utc(2025))),
         Step("2025", (utc(2022), utc(2025)), (utc(2025), utc(2026))),
         Step("2026 first half", (utc(2023), utc(2026)), (utc(2026), utc(2026, 7)))]


class Crash(NamedTuple):
    coin: str
    size: float                       # the size that was asked for, not the size it had
    t: int                            # when the crash hour closed
    price: float
    top: float
    day_usd: float                    # dollars traded on a normal day


class Signal(NamedTuple):
    coin: str
    size: float
    t: int
    price: float
    low: float                        # the lowest price of the crash
    top: float
    day_usd: float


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
    width: float                      # how far below the purchase the stop was


# Finding signals ---------------------------------------------------------------------------------------
def _bars(h: History, a: int, b: int) -> List[Bar]:
    return [x for x in (h.bar(HOUR, t) for t in range(a, b, HOUR)) if x]


def _plausible(h: History, day: int) -> bool:
    """Could an hour of this day be a crash, as far as the daily candles tell? They differ a little from the hourly ones."""
    days = h.days()
    today, before = days.get(day), days.get(day - DAY)
    if today is None or today.low > (1.01 - SIZES[0]) * max(today.high, before.high if before else 0.0):
        return False
    usd = sum(b.volume * b.high for b in (days.get(day - i * DAY) for i in range(NORMAL + 3)) if b)
    return usd >= 0.95 * LEAST_USD * NORMAL


def _crash(h: History, t: int, size: float) -> Optional[Crash]:
    """The crash of the hour that starts at `t`, if it is one."""
    b = h.bar(HOUR, t)
    if b is None:
        return None
    last = _bars(h, t - 23 * HOUR, t + HOUR)
    top = max(x.high for x in last)
    if b.close > top * (1 - size) + 1e-12 * top:
        return None
    normal = sum(_usd(x) for x in _bars(h, t - 23 * HOUR - NORMAL * DAY, t - 23 * HOUR)) / NORMAL
    if normal < LEAST_USD or sum(_usd(x) for x in last) < TIMES_USUAL * normal:
        return None
    return Crash(h.coin, size, t + HOUR, b.close, top, normal)


def _low_of_top(h: History, bar: Bar) -> float:
    """The lowest price in the hour of the highest one, after that highest one."""
    minutes = [b for b in (h.bar(MINUTE, t) for t in range(bar.start, bar.start + HOUR, MINUTE)) if b]
    if not minutes:
        return bar.close
    at = max(range(len(minutes)), key=lambda i: (minutes[i].high, i))
    return min([b.low for b in minutes[at + 1:]] + [minutes[at].close])


def _dry(h: History, c: Crash) -> Tuple[Optional[Signal], int]:
    """The signal of this crash, if there is one, and the start of the hour after which the crash is over."""
    hour = c.t - HOUR
    begin = hour - 23 * HOUR
    known = {b.start: b for b in _bars(h, begin, hour + HOUR)}
    peak = max(b.start for b in known.values() if b.high == c.top)
    lows = {t: b.low for t, b in known.items() if t > peak}
    lows[peak] = _low_of_top(h, known[peak])
    busiest = max(_usd(b) for b in known.values())
    for t in range(hour + HOUR, hour + WAIT + HOUR, HOUR):
        if t + HOUR > h.end:
            break
        b = h.bar(HOUR, t)
        if b is None:
            continue
        known[t], lows[t], busiest = b, b.low, max(busiest, _usd(b))
        calm = [known.get(t - i * HOUR) for i in range(CALM)]
        earlier = [x for k, x in lows.items() if k <= t - CALM * HOUR]
        if not all(calm) or not earlier or min(lows[x.start] for x in calm) < min(earlier):
            continue
        if sum(_usd(x) for x in calm[:SPAN]) / SPAN > QUIETER * busiest:
            continue
        low = min(lows.values())
        back = b.close >= low + BACK * (c.top - low) - 1e-12 * c.top
        return None if back else Signal(c.coin, c.size, t + HOUR, b.close, low, c.top, c.day_usd), t
    return None, hour + WAIT


def find(h: History, start: int, end: int) -> Tuple[List[Signal], List[Crash]]:
    """Every signal from `start` to `end` for each size, and every crash, also those without a signal."""
    signals, crashes = [], []                    # type: List[Signal], List[Crash]
    for size in SIZES:
        t, told, seen = start - start % HOUR, -math.inf, -math.inf            # type: int, float, float
        while t < end:
            if not _plausible(h, t - t % DAY):
                t += DAY - t % DAY
                continue
            c = _crash(h, t, size)
            if c is None:
                t += HOUR
                continue
            if c.t - seen >= REPEAT:
                seen = c.t
                crashes.append(c)
            s, t = _dry(h, c)
            t += HOUR
            if s and s.t - told >= REPEAT:
                told = s.t
                signals.append(s)
    return [s for s in signals if start <= s.t < end], [c for c in crashes if start <= c.t < end]


# Following a purchase ----------------------------------------------------------------------------------
def _buy(h: History, start: int, limit: Optional[float]) -> Tuple[Path, float, float, float]:
    p = Path(h, start - AROUND, start + 2 * AROUND)
    return (p,) + take(p, start, True, ORDER, limit, start + PATIENCE)


def follow(h: History, s: Signal, hold: int, delay: int = DELAY) -> Optional[Result]:
    """Buy `delay` seconds after the signal and leave by the rule. None if there is no purchase."""
    level, start = s.low * (1 - UNDER), s.t + delay
    p, coins, money, bought = _buy(h, start, s.price * (1 + CHASE))
    if money < ORDER * (1 - 1e-6):
        return None
    minute = int(bought // MINUTE) * MINUTE
    if _touch(h, s.t, minute, level, 0.0)[0] is not None or any(minute <= x.t <= bought and x.price <= level for x in p.rows):
        return None
    entry, last = money / coins, bought + hold
    touched, _ = _touch(h, minute + MINUTE, int(last // MINUTE) * MINUTE, level, 0.0)
    return Result(h.coin, s.t, entry, bought, *leave(h, coins, entry, _away(p, start, entry, True), bought, last, "TIME", touched, level, AROUND),
                  1 - level / entry)


def hold(h: History, t: int, length: float) -> Optional[float]:
    """What a purchase at any moment brought after `length` seconds, without a stop. None if nobody was selling then."""
    p, coins, money, bought = _buy(h, t, None)
    if money < ORDER * (1 - 1e-6):
        return None
    entry = money / coins
    return leave(h, coins, entry, 0.0, bought, bought + length, "TIME", None, 0.0, AROUND)[3]


# Judging -----------------------------------------------------------------------------------------------
Trades = Dict[Tuple[str, float, int, int, int], Optional[Result]]              # (coin, size, time, hold, delay)


def in_period(signals: Sequence[Any], size: float, period: Tuple[int, int], day: bool = True) -> List[Any]:
    """Signals or crashes of this size, the most traded coin first when they come together."""
    return sorted((s for s in signals if s.size == size and period[0] <= s.t < period[1] and awake(s.t) == day), key=lambda s: (s.t, -s.day_usd, s.coin))


def play(signals: Sequence[Signal], results: Trades, setting: Setting, period: Tuple[int, int], delay: int = DELAY, day: bool = True) -> List[Result]:
    """Every trade of this setting in this period, also when many are open at once."""
    got = (results[(s.coin, s.size, s.t, setting[1], delay)] for s in in_period(signals, setting[0], period, day))
    return [r for r in got if r is not None]


def week_of(t: float) -> int:
    return int(t - 4 * DAY) // WEEK              # weeks start on Monday


def by_week(pairs: Iterable[Tuple[float, Optional[float]]]) -> Dict[int, float]:
    """The average of each week, from pairs of a time and a value."""
    out: Dict[int, List[float]] = {}
    for t, x in pairs:
        if x is not None:
            out.setdefault(week_of(t), []).append(x)
    return {w: sum(v) / len(v) for w, v in out.items()}


def weeks(rows: Sequence[Result]) -> Dict[int, List[Result]]:
    out: Dict[int, List[Result]] = {}
    for r in rows:
        out.setdefault(week_of(r.t), []).append(r)
    return out


def average(rows: Sequence[Result], what: Callable[[Result], float] = lambda r: r.net) -> Optional[float]:
    """The average per crash week."""
    return mean(list(by_week((r.t, what(r)) for r in rows).values()))


def learn(period: Tuple[int, int]) -> Tuple[int, int]:
    return period[0], period[1] - TAIL


def choose(scores: Dict[Setting, Tuple[int, Optional[float]]]) -> Optional[Setting]:
    """The highest average among settings with enough crash weeks, or None if none made money."""
    able = [(m, s) for s, (n, m) in scores.items() if n >= LEAST_CHOSEN and m is not None and m > 0]
    return max(able)[1] if able else None


def near(s: Setting) -> List[Setting]:
    return [(SIZES[1 - SIZES.index(s[0])], s[1]), (s[0], HOLDS[1 - HOLDS.index(s[1])])]


def account(rows: Sequence[Result]) -> Tuple[int, float, float]:
    """Two trades at once at most, first come first served. How many were made, the account at the end, and its largest fall."""
    taken: List[Tuple[Result, float]] = []
    for r in sorted(rows, key=lambda x: x.t):                   # those of one hour stay in their order
        if sum(q.sold > r.t for q, _ in taken) < 2:
            taken.append((r, at_most(RISK, 1.0, r.width, BOOK, FEE)))
    now = top = 1.0
    worst = 0.0
    for r, share in sorted(taken, key=lambda x: x[0].sold):
        now *= 1 + share * r.net
        top = max(top, now)
        worst = max(worst, 1 - now / top)
    return len(taken), now, worst


class _Week(NamedTuple):
    t: int
    net: float


def lines(tested: Dict[str, List[Result]], chosen: Dict[str, Optional[Setting]], late: Sequence[Result], around: Dict[Setting, Optional[float]],
          bitcoin: Optional[float], at_random: Optional[float]) -> List[Line]:
    """Lines 1 to 14. `late` holds the same signals bought an hour later, `around` the averages of the neighbouring settings."""
    rows = [r for name in tested for r in tested[name]]
    nets, week = [r.net for r in rows], by_week((r.t, r.net) for r in rows)
    values, each, coins, total = list(week.values()), mean(nets), {r.coin for r in rows}, sum(nets)
    found = mean(values)
    won, lost = sum(x for x in values if x > 0), -sum(x for x in values if x < 0)
    good = sum((average(v) or 0) > 0 for v in tested.values())
    per: Dict[str, float] = {}
    for r in rows:
        per[r.coin] = per.get(r.coin, 0.0) + r.net
    top = max(per.values()) / total if total > 0 else None
    luck = by_luck([_Week(4 * DAY + w * WEEK, x) for w, x in week.items()], draws=50_000, length=4)
    doubled, after, trimmed = average(rows, lambda r: r.net_doubled), average(late), mean(sorted(values)[:-3])
    made, final, fall = account(rows)
    up: Callable[[Optional[float]], bool] = lambda x: x is not None and x > 0
    better: Callable[[Optional[float]], bool] = lambda x: found is not None and x is not None and found > x
    enough = len(week) >= LEAST_WEEKS and len(rows) >= LEAST_TRADES and len(coins) >= LEAST_COINS
    return [
        Line(1, "Number of results", enough, "%d crash weeks, %d trades, %d coins" % (len(week), len(rows), len(coins)), "at least 60, 100 and 30"),
        Line(2, "Average per crash week", found is not None and found >= 0.015, _pct(found), "at least +1.50%"),
        Line(3, "Average per trade", up(each), _pct(each), "above zero"),
        Line(4, "Won in good weeks divided by lost in bad weeks", won > 0 and won >= 1.3 * lost, "%.2f" % (won / lost) if lost else "no losses" if won else "no trades", "at least 1.30"),
        Line(5, "Chance that luck alone did it", luck <= 0.05 / TRIED, "%.3f%%" % (100 * luck), "at most %.3f%%" % (5 / TRIED)),
        Line(6, "Costs doubled", up(doubled), _pct(doubled), "above zero"),
        Line(7, "Buying 1 hour later", up(after), _pct(after), "above zero"),
        Line(8, "Without the best 3 crash weeks", up(trimmed), _pct(trimmed), "above zero"),
        Line(9, "Test periods that make money", good >= 4, "%d of %d" % (good, len(tested)), "at least 4 of 5"),
        Line(10, "Largest part of the profit from one coin", top is not None and top <= 1 / 3, "no profit" if top is None else "%.0f%%" % (100 * top), "at most 33%"),
        Line(11, "Neighbouring settings that make money", bool(around) and all(up(x) for x in around.values()), "%d of %d" % (sum(up(x) for x in around.values()), len(around)), "all"),
        Line(12, "Better than holding Bitcoin over the same hours", better(bitcoin), "%s against %s" % (_pct(found), _pct(bitcoin)), "better"),
        Line(13, "Better than buying at a random time", better(at_random), "%s against %s" % (_pct(found), _pct(at_random)), "better"),
        Line(14, "The account, two trades at once", made > 0 and final > 1 and fall < 0.10, "%d trades, %+.2f%%, largest fall %.2f%%" % (made, 100 * (final - 1), 100 * fall), "higher, fall below 10%"),
    ]


def counts(signals: Sequence[Signal]) -> Dict[float, Dict[str, Tuple[int, int, int]]]:
    """Crash weeks, signals and coins of each size in each test period and together. Looks at no price after a signal."""
    last = STEPS[-1].test[1] - TAIL
    out: Dict[float, Dict[str, Tuple[int, int, int]]] = {}
    for size in SIZES:
        groups = {s.name: in_period(signals, size, (s.test[0], min(s.test[1], last))) for s in STEPS}
        groups["together"] = [x for v in groups.values() for x in v]
        out[size] = {name: (len({week_of(x.t) for x in v}), len(v), len({x.coin for x in v})) for name, v in groups.items()}
    return out
