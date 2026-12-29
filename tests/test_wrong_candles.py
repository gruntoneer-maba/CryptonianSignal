"""Coinbase sometimes answers with the candle of a whole week or month where an hour without trades should be missing."""
from cryptonian.bars import DAY, HOUR
from cryptonian.spike_history import CANDLES, History
from cryptonian.spike_test import utc

MONDAY = utc(2024, 1, 15)


class Answers:
    """Hourly and daily candles as [start, low, high, open, close, volume]."""
    traded = frozenset()

    def __init__(self, hours, days):
        self.rows = {3600: hours, 86400: days}

    def get(self, path):
        m = CANDLES.fullmatch(path)
        return [r for r in self.rows[int(m[2])] if int(m[3]) <= r[0] <= int(m[4])]


def test_the_candle_of_a_whole_week_is_not_an_hour():
    week = [MONDAY, 0.5, 2.0, 1.0, 1.8, 7_000.0]
    good = [MONDAY + HOUR, 0.99, 1.01, 1.0, 1.0, 40.0]
    h = History(Answers([week, good], [[MONDAY, 0.98, 1.02, 1.0, 1.0, 1_000.0]]), "AAA", MONDAY + 30 * DAY)
    assert h.bar(HOUR, MONDAY) is None and h.bar(HOUR, MONDAY + HOUR).volume == 40.0


def test_an_hour_on_a_day_without_trades_is_wrong_too():
    h = History(Answers([[MONDAY, 0.5, 2.0, 1.0, 1.8, 7_000.0]], []), "AAA", MONDAY + 30 * DAY)
    assert h.bar(HOUR, MONDAY) is None


def test_a_real_hour_at_midnight_stays():
    h = History(Answers([[MONDAY, 0.98, 1.02, 1.0, 1.0, 1_000.0]], [[MONDAY, 0.98, 1.02, 1.0, 1.0, 1_000.0]]), "AAA", MONDAY + 30 * DAY)
    assert h.bar(HOUR, MONDAY).volume == 1_000.0
    old = utc(2019, 12, 30)                                     # no daily candles are read from before 2020
    assert History(Answers([[old, 1, 1, 1, 1, 5.0]], []), "AAA", MONDAY).bar(HOUR, old).volume == 5.0
