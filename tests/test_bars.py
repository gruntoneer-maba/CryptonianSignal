import datetime as dt

import pytest

from cryptonian.bars import DAY, HOUR, Bar, resample
from cryptonian.sessions import in_weekly_closure


def ts(*a):
    return int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp())


def hour(i, o, h, l, c, v=1.0):
    return Bar(i * HOUR, o, h, l, c, v)


def test_four_hourly_candle_combines_its_hours():
    bars = [hour(0, 10, 12, 9, 11, 1), hour(1, 11, 15, 11, 14, 2), hour(2, 14, 14, 5, 6, 3), hour(3, 6, 8, 6, 7, 4)]
    assert resample(bars, 4 * HOUR, now=4 * HOUR) == [Bar(0, 10, 15, 5, 7, 10)]


def test_unfinished_candle_is_not_returned():
    bars = [hour(i, 1, 1, 1, 1) for i in range(6)]
    assert [b.start for b in resample(bars, 4 * HOUR, now=6 * HOUR)] == [0]


def test_candle_with_a_missing_hour_still_closes_on_time():
    bars = [hour(0, 1, 1, 1, 1), hour(3, 2, 2, 2, 2)]
    assert resample(bars, 4 * HOUR, now=4 * HOUR) == [Bar(0, 1, 2, 1, 2, 2)]


def test_resample_refuses_a_timeframe_that_does_not_fit_a_day():
    with pytest.raises(ValueError):
        resample([], 7 * HOUR, now=DAY)


@pytest.mark.parametrize("when,closed", [
    (ts(2026, 1, 9, 22), True),    # Friday, winter: 16:00 Chicago = 22:00 UTC
    (ts(2026, 1, 9, 21), False),
    (ts(2026, 7, 10, 21), True),   # Friday, summer: 16:00 Chicago = 21:00 UTC
    (ts(2026, 7, 10, 22), False),
    (ts(2026, 1, 8, 22), False),   # an ordinary Thursday
])
def test_weekly_closure_follows_chicago_daylight_saving(when, closed):
    assert in_weekly_closure(when) is closed


def test_closure_moves_to_thursday_when_friday_is_a_holiday():
    assert in_weekly_closure(ts(2026, 12, 24, 22)) is True    # Christmas Day is a Friday
    assert in_weekly_closure(ts(2026, 12, 25, 22)) is False
    assert in_weekly_closure(ts(2026, 4, 2, 21)) is True      # Good Friday 2026 is 3 April


def test_juneteenth_does_not_move_the_closure():
    # Seen in the recorded candles: the contracts closed on Friday 19 June 2026 itself.
    assert in_weekly_closure(ts(2026, 6, 19, 21)) is True
    assert in_weekly_closure(ts(2026, 6, 18, 21)) is False
