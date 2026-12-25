"""The weekly maintenance closure of Coinbase Derivatives: Friday 16:00 to 17:00 Chicago time.

It moves to Thursday when Friday is an exchange holiday. The holiday list below is the usual US
market calendar, worked out by rule. It is an ASSUMPTION: Coinbase publishes its own calendar.
Juneteenth is left out because the contracts closed on that Friday itself in 2026.
"""
from __future__ import annotations

import datetime as dt
from functools import lru_cache
from zoneinfo import ZoneInfo

CHICAGO = ZoneInfo("America/Chicago")
THURSDAY, FRIDAY, SATURDAY = 3, 4, 5


def in_weekly_closure(ts: int) -> bool:
    t = dt.datetime.fromtimestamp(ts, CHICAGO)
    if t.hour != 16:
        return False
    if t.weekday() == FRIDAY:
        return not _holiday_friday(t.date())
    return t.weekday() == THURSDAY and _holiday_friday(t.date() + dt.timedelta(days=1))


@lru_cache(maxsize=4096)
def _holiday_friday(friday: dt.date) -> bool:
    if friday == _easter(friday.year) - dt.timedelta(days=2):
        return True
    saturday = friday + dt.timedelta(days=1)
    fixed = {(7, 4), (12, 25)}
    if (friday.month, friday.day) in fixed | {(1, 1)}:
        return True
    return (saturday.month, saturday.day) in fixed  # a Saturday holiday is observed on Friday


def _easter(year: int) -> dt.date:
    a, b, c = year % 19, year // 100, year % 100
    d = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    e = (32 + 2 * (b % 4) + 2 * (c // 4) - d - c % 4) % 7
    f = d + e - 7 * ((a + 11 * d + 22 * e) // 451) + 114
    return dt.date(year, f // 31, f % 31 + 1)
