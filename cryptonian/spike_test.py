"""Does buying a spike make money? Finds past spikes with the app's own rule and follows every purchase through real trades.

The rules are docs/SPIKE_PROTOCOL.md, approved before any result. Reads data only. It can't place an order.
"""
from __future__ import annotations

import math
import random
from bisect import bisect_left, bisect_right
from datetime import datetime, timedelta
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from .bars import DAY, HOUR
from .spike_history import History, Trade
from .spikes import EXITS, MINUTE, RISES, RULES, Exit, at_most, is_spike, leave

FIVE = 5 * MINUTE
TICK = 5                              # the app sees one price for each coin every 5 seconds
DELAY, DELAYS = 120, (30, 120, 300)
FEE, ORDER = 0.005, 100.0
PATIENCE = 5 * MINUTE                 # a purchase that takes longer is dropped
RISK = 0.0025
BOOK = 0.005                          # what the spread is assumed to take when the size is set
IRELAND, AWAKE = ZoneInfo("Europe/Dublin"), (7, 23)
LEAST_CHOSEN = 100
Setting = Tuple[float, str]
SETTINGS: List[Setting] = [(r, e) for r in RISES for e in EXITS]
SIBLING = {"target4": "target8", "target8": "target4", "trail4": "trail8", "trail8": "trail4"}


def utc(year: int, month: int = 1, day: int = 1) -> int:
    return int((datetime(year, month, day) - datetime(1970, 1, 1)).total_seconds())


class Step(NamedTuple):
    name: str
    learn: Tuple[int, int]
    test: Tuple[int, int]


STEPS = [Step("2024", (utc(2021), utc(2024)), (utc(2024), utc(2025))),
         Step("2025", (utc(2022), utc(2025)), (utc(2025), utc(2026))),
         Step("2026 first half", (utc(2023), utc(2026)), (utc(2026), utc(2026, 7)))]
FINAL = (utc(2026, 7), utc(2027))


class Spike(NamedTuple):
    coin: str
    rise: float                       # the size that was asked for, not the size it had
    t: int
    day_usd: float


class Result(NamedTuple):
    coin: str
    t: int                            # when the spike was seen
    entry: float
    exit: float
    reason: str
    sold: float
    net: float                        # share of the amount bought, after fees
    net_doubled: float


def awake(t: float) -> bool:
    return AWAKE[0] <= datetime.fromtimestamp(t, IRELAND).hour < AWAKE[1]


# Finding spikes ----------------------------------------------------------------------------------------
def _busy_hours(h: History, start: int, end: int) -> Iterable[int]:
    """Hours in which a spike is not ruled out by the hourly candles."""
    days, least = h.days(), RISES[0]
    known = sorted(days)
    for at, day in enumerate(known):
        if day + DAY <= start or day >= end:
            continue
        b, p = days[day], days[known[at - 1]] if at else None
        near = p if p and p.start == day - DAY else None
        if (b.volume * b.high + (near.volume * near.high if near else 0) < RULES.least_day_usd
                or b.high < min(b.low, p.low if p else b.low) * (1 + least) - 1e-12):
            continue
        last = p                                                # the last candle before this hour, however old
        for t in range(day - 2 * HOUR, day + DAY, HOUR):
            bar = h.bar(HOUR, t)
            if bar is None:
                continue
            before, last = last, bar
            if t < day or t + HOUR <= start or t >= end:
                continue
            low = min(bar.low, before.low) if before else bar.low
            if bar.high < low * (1 + least) - 1e-12:
                continue
            past = h.bar(HOUR, t - HOUR)
            if bar.volume * bar.high + (past.volume * past.high if past else 0) < RULES.least_usd:
                continue
            if _coins(h, t - DAY, t + HOUR) * bar.high < RULES.least_day_usd:
                continue
            if (bar.volume + (past.volume if past else 0)) * bar.high < _least(h, t, low):
                continue
            yield t


def _coins(h: History, a: int, b: int) -> float:
    return sum(x.volume for x in (h.bar(HOUR, t) for t in range(a, b, HOUR)) if x)


def _least(h: History, hour: int, low: float) -> float:
    """The least that a spike in this hour must have traded, if the day before was as quiet as the whole hours allow."""
    return max(RULES.least_usd, RULES.times_usual * _coins(h, hour - 23 * HOUR, hour - HOUR) * low * RULES.window / DAY)


def _busy_fives(h: History, hours: Iterable[int]) -> Iterable[Tuple[int, List[int]]]:
    """Of each hour, the five minutes in which a spike is not ruled out by the 5-minute candles."""
    bars: Dict[int, Any] = {}
    until = -1
    for hour in hours:
        if hour + HOUR > until:                                # one question covers this hour, the one before and the next 23
            bars, until = h.block(FIVE, hour - HOUR), hour + DAY
        kept = []
        for f in range(hour, hour + HOUR, FIVE):
            b, p = bars.get(f), bars.get(f - FIVE)
            if b is None:
                continue
            older = next((bars[k] for k in range(f - FIVE, hour - HOUR - 1, -FIVE) if k in bars and k < f - FIVE), None)
            # The price 5 minutes before lies in the part before this one, or is the last one before that.
            low = min([older.close] + ([p.low] if p else [])) if older else 0.0          # 0: that price is not known here
            if b.high >= low * (1 + RISES[0]) - 1e-12 and (b.volume + (p.volume if p else 0)) * b.high >= _least(h, hour, low):
                kept.append(f)
        if kept:
            yield hour, kept


def _busy_minutes(h: History, hour: int, fives: Sequence[int]) -> List[int]:
    """Minutes in these five-minute parts in which a spike is not ruled out by the minute candles."""
    bars = [(m, h.bar(MINUTE, m)) for m in range(fives[0] - 10 * MINUTE, fives[-1] + FIVE, MINUTE)]
    seen = [(m, b) for m, b in bars if b]
    out = []
    for i, (m, b) in enumerate(seen):
        if m - m % FIVE not in fives:
            continue
        # The price 5 minutes before lies in the minute m - 5, or is the last one before it. The minutes beside it count too,
        # because Coinbase's candles and trade times can differ a little.
        usd = sum(x.volume * x.high for n, x in seen[max(0, i - 5):i + 1] if n >= m - 5 * MINUTE)
        older = next((x for n, x in reversed(seen[:i]) if n < m - 6 * MINUTE), None)
        low = min([older.close] + [x.low for n, x in seen[max(0, i - 6):i] if m - 6 * MINUTE <= n <= m - 4 * MINUTE]) if older else 0.0
        if b.high >= low * (1 + RISES[0]) - 1e-12 and usd >= _least(h, hour, low):
            out.append(m)
    return out


def find(h: History, start: int, end: int) -> List[Spike]:
    """Every spike from `start` to `end`, as the app would have seen it, for each of the three sizes."""
    out: List[Spike] = []
    days = h.days()
    if not days:
        return out
    listed, told = min(days), {r: None for r in RISES}         # type: Dict[float, Optional[int]]
    groups: List[List[int]] = []
    for hour, fives in _busy_fives(h, _busy_hours(h, start - RULES.quiet, end)):      # earlier spikes still impose quiet hours
        for m in _busy_minutes(h, hour, fives):
            if groups and m - groups[-1][-1] <= 10 * MINUTE:
                groups[-1].append(m)
            else:
                groups.append([m])
    for g in groups:
        if all(told[r] is not None and g[-1] + MINUTE - told[r] < RULES.quiet for r in RISES):
            continue
        # Coinbase's trade times are sometimes a minute or two off its own candles, so the minutes around are looked at too.
        around = sorted({m + k * MINUTE for m in g for k in (-1, 0, 1, 2, 3)})
        rows = h.trades(around[0] - RULES.window - 2 * MINUTE, around[-1] + MINUTE)
        times = [x.t for x in rows]
        for m in around:
            for t in range(m + TICK, m + MINUTE + 1, TICK):
                _look(h, rows, times, t, listed, told, out)
    return [s for s in out if start <= s.t < end]


def _look(h: History, rows: List[Trade], times: List[float], t: int, listed: int, told: Dict[float, Optional[int]], out: List[Spike]) -> None:
    now = bisect_right(times, t)
    if not now or times[now - 1] <= t - TICK:
        return                                                  # no trade since the last look: no message
    then = bisect_right(times, t - RULES.window)
    if not then:
        return
    before, risen = rows[then - 1].price, rows[now - 1].price / rows[then - 1].price - 1
    if risen < RISES[0] - 1e-12:
        return
    minute = t // MINUTE * MINUTE
    inside = rows[bisect_left(times, minute - RULES.window + MINUTE):now]
    amount, usd = sum(x.size for x in inside), sum(x.size * x.price for x in inside)
    day_usd = max(0.0, _day_coins(h, rows, times, t, now) - amount) * before
    for r in RISES:
        if is_spike(risen, usd, day_usd, t - listed, None if told[r] is None else t - told[r], RULES._replace(rise=r)):
            told[r] = t
            out.append(Spike(h.coin, r, t, day_usd))


def _day_coins(h: History, rows: List[Trade], times: List[float], t: int, now: int) -> float:
    """Coins traded in the 24 hours up to `t`: whole hours, the minutes of this hour, and the trades of this minute."""
    hour, minute = t // HOUR * HOUR, t // MINUTE * MINUTE
    first = h.bar(HOUR, hour - DAY)
    total = _coins(h, hour - DAY + HOUR, hour) + (first.volume * (1 - (t - hour) / HOUR) if first else 0.0)
    total += sum(b.volume for b in (h.bar(MINUTE, m) for m in range(hour, minute, MINUTE)) if b)
    return total + sum(x.size for x in rows[bisect_left(times, minute):now])


# Following a purchase ----------------------------------------------------------------------------------
class Path:
    """The trades after a moment. It reads further by itself when a sale takes longer, up to the end of the history."""

    def __init__(self, h: History, start: float, end: float):
        self.h, self.end = h, end
        self.rows = h.trades(start, end)
        self.times = [x.t for x in self.rows]

    def more(self) -> bool:
        while self.end < self.h.end:
            step = max(2 * HOUR, self.end - self.times[0] if self.times else 0)      # look further each time
            a, self.end = self.end, min(self.h.end, self.end + step)
            new = [x for x in self.h.trades(a, self.end) if x.t > a]
            if new:
                self.rows += new
                self.times += [x.t for x in new]
                return True
        return False


class Fill(NamedTuple):
    price: float
    t: float
    distance: float                   # share of the price between the fill and the middle of the market


def _middle(rows: Sequence[Trade], before: int) -> Optional[float]:
    bought = next((x.price for x in reversed(rows[:before]) if x.buy), None)
    sold = next((x.price for x in reversed(rows[:before]) if not x.buy), None)
    return (bought + sold) / 2 if bought and sold else None


def fill(p: Path, t: float, buy: bool, usd: Optional[float] = None, size: Optional[float] = None, patience: Optional[float] = None) -> Optional[Fill]:
    """The average price of the trades after `t` that others made in the same direction, until the order is filled."""
    at = start = bisect_right(p.times, t)
    left, coins, money = usd if buy else size, 0.0, 0.0
    while True:
        while at < len(p.rows):
            x = p.rows[at]
            if patience is not None and x.t > t + patience:
                return None
            if x.buy == buy:
                part = min(x.size, left / x.price if buy else left)
                coins, money = coins + part, money + part * x.price
                left -= part * x.price if buy else part
                if left <= 1e-9 * (usd if buy else size):
                    price, middle = money / coins, _middle(p.rows, start)
                    return Fill(price, x.t, max(0.0, (price / middle - 1) * (1 if buy else -1)) if middle else 0.0)
            at += 1
        if patience is not None and p.end >= t + patience or not p.more():
            return None


def _net(entry: float, out: float, fee: float) -> float:
    return out * (1 - fee) / (entry * (1 + fee)) - 1


def follow(h: History, t: int, rule: Exit, delay: int = DELAY, path: Optional[Path] = None) -> Optional[Result]:
    """Buy `delay` seconds after `t` and leave by the rule. None if the purchase could not be filled in time."""
    p = path or Path(h, t - 10 * MINUTE, t + delay + rule.longest + 15 * MINUTE)
    start = t + delay
    bought = fill(p, start, True, usd=ORDER, patience=PATIENCE)
    if bought is None:
        return None
    entry, size = bought.price, ORDER / bought.price
    limit, high, waiting, decided = start + rule.longest, entry, size, None      # type: float, float, float, Optional[Tuple[str, float]]
    at = bisect_right(p.times, bought.t)
    look = (bought.t // TICK + 1) * TICK                       # the app's next look at the price
    while decided is None or decided[0] == "TRAIL" and decided[1] > limit:
        if at == len(p.rows) and (p.end >= limit or not p.more()):
            decided = ("TIME", limit) if decided is None or decided[1] > limit else decided
            break
        x = p.rows[at]
        if x.t > limit:
            decided = ("TIME", limit)
            break
        if rule.trail is not None:
            if decided is None and x.t > look:                 # the price at the last look was the trade before this one
                seen = p.rows[at - 1].price
                high, moment = max(high, seen), look
                look = (x.t // TICK + (x.t % TICK > 0)) * TICK
                if leave(rule, entry, high, seen, moment - start) == "TRAIL":
                    decided = ("TRAIL", moment + delay)
                    continue
        else:
            why = leave(rule, entry, high, x.price, 0.0)
            if why == "STOP":
                decided = ("STOP", x.t)
                break
            if why == "TARGET" and x.buy:
                waiting -= x.size
                if waiting <= 1e-9 * size:
                    price = entry * (1 + rule.target)
                    return Result(h.coin, t, entry, price, "TARGET", x.t, _net(entry, price, FEE), _net(entry * (1 + bought.distance), price, 2 * FEE))
        at += 1
    reason, moment = decided
    sold = fill(p, moment, False, size=size)
    if sold is None:
        return Result(h.coin, t, entry, 0.0, "HALTED", moment, -1.0, -1.0)
    return Result(h.coin, t, entry, sold.price, reason, sold.t, _net(entry, sold.price, FEE),
                  _net(entry * (1 + bought.distance), sold.price * (1 - sold.distance), 2 * FEE))


# One trade at a time -----------------------------------------------------------------------------------
Trades = Dict[Tuple[str, int, str, int], Optional[Result]]    # (coin, time, exit, delay)


def play(spikes: Sequence[Spike], results: Trades, setting: Setting, period: Tuple[int, int], delay: int = DELAY, day: bool = True) -> List[Result]:
    """The trades one person would have made with this setting. The coin with the busier day wins a tie."""
    out, free = [], -math.inf
    for s in sorted((s for s in spikes if s.rise == setting[0] and period[0] <= s.t < period[1] and awake(s.t) == day), key=lambda s: (s.t, -s.day_usd, s.coin)):
        if s.t < free:
            continue
        r = results[(s.coin, s.t, setting[1], delay)]
        if r is not None:
            out.append(r)
            free = r.sold
    return out


# Judging -----------------------------------------------------------------------------------------------
def mean(values: Sequence[float]) -> Optional[float]:
    return sum(values) / len(values) if values else None


def choose(scores: Dict[Setting, Tuple[int, Optional[float]]]) -> Optional[Setting]:
    """The highest average among settings with enough trades, or None if none made money."""
    able = [(m, s) for s, (n, m) in scores.items() if n >= LEAST_CHOSEN and m is not None and m > 0]
    return max(able)[1] if able else None


def near(setting: Setting) -> List[Setting]:
    at = RISES.index(setting[0])
    return [(RISES[j], setting[1]) for j in (at - 1, at + 1) if 0 <= j < len(RISES)] + [(setting[0], SIBLING[setting[1]])]


def _weeks(rows: Sequence[Any], length: int = 1) -> List[Tuple[float, int]]:
    weeks: Dict[int, List[float]] = {}
    for r in rows:
        weeks.setdefault((r.t - 4 * DAY) // (7 * length * DAY), []).append(r.net)      # weeks start on Monday
    return [(sum(v), len(v)) for v in weeks.values()]


def by_luck(rows: Sequence[Any], draws: int = 20_000, seed: int = 1, length: int = 1) -> float:
    """How often trades without any average profit would have looked this good. Resampled in blocks of `length` weeks."""
    if not rows:
        return 1.0
    found, rng = mean([r.net for r in rows]), random.Random(seed)
    weeks = [(total - n * found, n) for total, n in _weeks(rows, length)]
    hits = 0
    for _ in range(draws):
        pick = rng.choices(weeks, k=len(weeks))
        hits += sum(a for a, _ in pick) / sum(n for _, n in pick) >= found
    return (hits + 1) / (draws + 1)


def expected(rows: Sequence[Result], trades: int, draws: int = 5_000, seed: int = 2) -> Tuple[float, float]:
    """The range that holds nine of ten averages of `trades` trades, if nothing has changed."""
    weeks: Dict[int, List[float]] = {}
    for r in rows:
        weeks.setdefault((r.t - 4 * DAY) // (7 * DAY), []).append(r.net)
    groups, rng, out = list(weeks.values()), random.Random(seed), []
    for _ in range(draws):
        got: List[float] = []
        while len(got) < trades:
            got += rng.choice(groups)
        out.append(sum(got[:trades]) / trades)
    out.sort()
    return out[int(0.05 * draws)], out[int(0.95 * draws) - 1]


def share(exit_name: str) -> float:
    """The part of the account that goes into one trade, so that a stop costs the risk that was allowed."""
    e = EXITS[exit_name]
    return at_most(RISK, 1.0, e.stop or e.trail, BOOK, FEE)


def deepest(rows: Sequence[Result], sizes: Sequence[float]) -> float:
    account = top = 1.0
    worst = 0.0
    for r, s in zip(rows, sizes):
        account *= 1 + s * r.net
        top = max(top, account)
        worst = max(worst, 1 - account / top)
    return worst


class Line(NamedTuple):
    number: int
    name: str
    passed: bool
    found: str
    needed: str


def _pct(x: Optional[float]) -> str:
    return "no trades" if x is None else "%+.2f%%" % (100 * x)


def lines(tested: Dict[str, List[Result]], chosen: Dict[str, Optional[Setting]], late: Sequence[Result], around: Dict[Setting, Optional[float]],
          at_random: Optional[float]) -> List[Line]:
    """Lines 1 to 12. `late` holds the same trades bought after 5 minutes, `around` the averages of the neighbouring settings."""
    rows = [r for name in tested for r in tested[name]]
    nets = [r.net for r in rows]
    average, coins_, total = mean(nets), {r.coin for r in rows}, sum(nets)
    won, lost = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    kept = sorted(nets)[:len(nets) - math.ceil(0.02 * len(nets))] if nets else []
    good = sum((mean([r.net for r in v]) or 0) > 0 for v in tested.values())
    per: Dict[str, float] = {}
    for r in rows:
        per[r.coin] = per.get(r.coin, 0.0) + r.net
    top = max(per.values()) / total if total > 0 else None
    luck, doubled = by_luck(rows), mean([r.net_doubled for r in rows])
    after5, trimmed = mean([r.net for r in late]), mean(kept)
    fall = deepest(rows, [share(chosen[name][1]) for name in tested for _ in tested[name]])
    up = lambda x: x is not None and x > 0
    return [
        Line(1, "Number of trades", len(rows) >= 200 and len(coins_) >= 30, "%d in %d coins" % (len(rows), len(coins_)), "at least 200 in 30 coins"),
        Line(2, "Average profit per trade", average is not None and average >= 0.005, _pct(average), "at least +0.50%"),
        Line(3, "Money won divided by money lost", won > 0 and won >= 1.2 * lost, "%.2f" % (won / lost) if lost else "no losses" if won else "no trades", "at least 1.20"),
        Line(4, "Chance that luck alone did it", luck <= 0.05 / len(SETTINGS), "%.2f%%" % (100 * luck), "at most %.2f%%" % (5 / len(SETTINGS))),
        Line(5, "Costs doubled", up(doubled), _pct(doubled), "above zero"),
        Line(6, "Buying 5 minutes after the spike", up(after5), _pct(after5), "above zero"),
        Line(7, "Without the best 2% of trades", up(trimmed), _pct(trimmed), "above zero"),
        Line(8, "Test periods that make money", good >= 2, "%d of %d" % (good, len(tested)), "at least 2 of 3"),
        Line(9, "Largest part of the profit from one coin", top is not None and top <= 1 / 3, "no profit" if top is None else "%.0f%%" % (100 * top), "at most 33%"),
        Line(10, "Neighbouring settings that make money", bool(around) and all(up(x) for x in around.values()), "%d of %d" % (sum(up(x) for x in around.values()), len(around)), "all"),
        Line(11, "Better than buying at a random time", average is not None and at_random is not None and average > at_random, "%s against %s" % (_pct(average), _pct(at_random)), "better"),
        Line(12, "Largest fall of the account", bool(rows) and fall < 0.10, "%.1f%%" % (100 * fall), "below 10%"),
    ]


def random_moment(s: Result, seed: int) -> int:
    """A random time in the week before, within the same waking hours. The same seed gives the same time."""
    rng = random.Random("%d %s %d" % (seed, s.coin, s.t))
    while True:
        t = s.t - rng.randrange(HOUR, 7 * DAY)
        if awake(t):
            return t
