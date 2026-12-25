import pytest

from cryptonian.bars import Bar
from cryptonian.funding import (ConstantFunding, RecordedFunding, estimate_from_closes,
                                funding_cash, hourly_premium, next_rate)
from tests.specs import BTC


def test_coinbase_example_long_pays_ten_cents():
    # help.coinbase.com examples page: +0.010% on one nano BTC at a 100,000 mark.
    # (The coinbase.com/learn copy of this example prints $1.00, which contradicts its own formula.)
    assert funding_cash(BTC, +1, 1, 100_000, 0.0001) == pytest.approx(-0.10)


def test_coinbase_example_rate_flip_nets_nineteen_cents():
    total = funding_cash(BTC, +1, 1, 100_000, 0.0002) + funding_cash(BTC, +1, 1, 100_000, -0.00001)
    assert total == pytest.approx(-0.19)


def test_short_receives_what_the_long_pays():
    assert funding_cash(BTC, -1, 1, 100_000, 0.0001) == pytest.approx(0.10)


def test_premium_is_average_basis_over_24():
    # basis samples +24 bps and +48 bps average 36 bps; one hour is a 24th of that
    assert hourly_premium([(100_240, 100_000), (100_480, 100_000)]) == pytest.approx(0.00015)


def test_rate_blends_75_percent_new_and_25_percent_previous():
    assert next_rate(premium=0.0004, previous=0.0) == pytest.approx(0.0003)
    assert next_rate(premium=0.0, previous=0.0004) == pytest.approx(0.0001)


def _bar(start, close):
    return Bar(start, close, close, close, close, 1.0)


def test_estimate_is_stamped_at_hour_end_and_skips_hours_without_futures():
    fut = [_bar(0, 100_240), _bar(7200, 100_240)]
    spot = [_bar(0, 100_000), _bar(3600, 100_000), _bar(7200, 100_000)]
    est = estimate_from_closes(fut, spot)
    assert sorted(est) == [3600, 10800]
    assert est[3600] == pytest.approx(0.0001 * 0.75)
    assert est[10800] == pytest.approx(0.0001 * 0.75 + 0.0001 * 0.75 * 0.25)


def test_recorded_funding_falls_back_and_says_so():
    src = RecordedFunding({3600: 0.0002}, fallback=ConstantFunding(long_pays=0.00003))
    assert src.rate(3600, +1) == (0.0002, "RECORDED")
    assert src.rate(7200, +1) == (0.00003, "ASSUMED")


def test_assumed_funding_never_pays_income_to_shorts():
    src = ConstantFunding(long_pays=0.00003)
    rate, _ = src.rate(3600, -1)
    assert funding_cash(BTC, -1, 1, 100_000, rate) == 0
