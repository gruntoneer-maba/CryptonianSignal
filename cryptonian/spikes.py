"""What counts as a spike in a spot price, and when to leave after one. Every number about spikes lives in this file.

TESTED AND FAILED. In a backtest on past prices from 2021 to mid-2026, buying after these spikes lost money on average with every
exit rule below, before and after fees. An alert built on it is market information, never a signal. The test imported these
same functions, so its result is about these alerts.
"""
from __future__ import annotations

from typing import Dict, NamedTuple, Optional, Sequence, Tuple

from .bars import DAY, HOUR

MINUTE = 60


class Rules(NamedTuple):
    rise: float = 0.05                 # above the price at the start of the window
    window: int = 5 * MINUTE
    least_usd: float = 50_000.0        # traded inside the window
    times_usual: float = 10.0          # and this many times the average window of the day before it
    least_day_usd: float = 250_000.0   # traded in the day before the window
    least_age: int = 7 * DAY           # since the coin was first traded here
    quiet: int = 6 * HOUR              # one alert for each coin in this time


RISES = (0.05, 0.08, 0.12)
RULES = Rules()


class Exit(NamedTuple):
    stop: Optional[float] = None       # below the buy price
    target: Optional[float] = None     # above the buy price
    trail: Optional[float] = None      # below the highest price since the buy, which counts as the first high
    longest: int = HOUR


EXITS: Dict[str, Exit] = {
    "target8": Exit(stop=0.05, target=0.08), "target4": Exit(stop=0.05, target=0.04),
    "trail8": Exit(trail=0.08), "trail4": Exit(trail=0.04),
}
DEFAULT_EXIT = "target8"               # a judgement, not a result


def earlier(history: Sequence[Tuple[float, float]], now: float, rules: Rules = RULES) -> Optional[float]:
    """The last price at or before the start of the window. `history` holds (time, price), oldest first."""
    found = None
    for t, price in history:
        if t > now - rules.window:
            break
        found = price
    return found


def rise(history: Sequence[Tuple[float, float]], price: float, now: float, rules: Rules = RULES) -> Optional[float]:
    before = earlier(history, now, rules)
    return price / before - 1 if before else None


def usual(usd_before: float, rules: Rules = RULES) -> float:
    """Dollars in an average window of the day before."""
    return usd_before * rules.window / DAY


def is_spike(risen: Optional[float], usd: float, usd_before: float, age: float, since_last: Optional[float], rules: Rules = RULES) -> bool:
    """`usd` was traded inside the window, `usd_before` in the 24 hours before it. `since_last` is the time since this coin's last alert."""
    return (risen is not None and risen >= rules.rise - 1e-12 and usd >= max(rules.least_usd, rules.times_usual * usual(usd_before, rules))
            and usd_before >= rules.least_day_usd and age >= rules.least_age and (since_last is None or since_last >= rules.quiet))


def first_stop(entry: float, rule: Exit) -> float:
    return entry * (1 - (rule.stop or rule.trail or 0.0))


def leave(rule: Exit, entry: float, high: float, price: float, held: float) -> Optional[str]:
    """Why to sell now, or None. `high` is the highest price since the buy, `held` the seconds since then."""
    if rule.stop is not None and price <= entry * (1 - rule.stop) + 1e-12:
        return "STOP"
    if rule.trail is not None and price <= max(entry, high) * (1 - rule.trail) + 1e-12:
        return "TRAIL"
    if rule.target is not None and price >= entry * (1 + rule.target) - 1e-12:
        return "TARGET"
    return "TIME" if held >= rule.longest else None


# Costs -----------------------------------------------------------------------------------------------
def book_cost(bids: Sequence[Tuple[float, float]], asks: Sequence[Tuple[float, float]], usd: float) -> Optional[float]:
    """The share lost by buying for `usd` and selling again at once, before fees. None if the order book is too thin."""
    left, bought = usd, 0.0
    for price, size in sorted(asks):
        part = min(left, price * size)
        bought, left = bought + part / price, left - part
        if left <= 1e-9 * usd:
            break
    rest, back = bought, 0.0
    for price, size in sorted(bids, reverse=True):
        part = min(rest, size)
        back, rest = back + part * price, rest - part
        if rest <= 1e-9 * bought:
            break
    if not bought or left > 1e-9 * usd or rest > 1e-9 * bought:
        return None
    return 1 - back / usd


def _kept(book: float, fee: float) -> float:
    """What is left of a dollar after buying and selling at an unchanged price."""
    return (1 - book) * (1 - fee) / (1 + fee)


def break_even(book: float, fee: float) -> float:
    """How far the price must rise before a sale pays back the costs of both sides."""
    return 1 / _kept(book, fee) - 1


def after_costs(change: float, book: float, fee: float) -> float:
    """What a price change is worth once both sides are paid for."""
    return (1 + change) * _kept(book, fee) - 1


def at_most(risk_usd: float, room_usd: float, stop: float, book: float, fee: float) -> float:
    """Dollars to put in, so that a sale at the stop loses no more than `risk_usd`, costs included. Never more than `room_usd`."""
    return max(0.0, min(risk_usd / -after_costs(-stop, book, fee), room_usd))

