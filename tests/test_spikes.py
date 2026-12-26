"""The definition of a spike, the ways out, and what both cost."""
import pytest

from cryptonian.bars import DAY, HOUR
from cryptonian.spikes import DEFAULT_EXIT, EXITS, RULES, after_costs, at_most, book_cost, break_even, earlier, first_stop, is_spike, leave, rise


def spike(**kw):
    return is_spike(**{**dict(risen=0.05, usd=50_000, usd_before=1_000_000, age=30 * DAY, since_last=None), **kw})


def test_a_spike_needs_every_part_of_its_definition():
    assert spike()
    assert not spike(risen=0.0499) and not spike(risen=None)
    assert not spike(usd=49_999)
    assert spike(usd=100_000, usd_before=2_880_000) and not spike(usd=99_999, usd_before=2_880_000)      # ten times an average five minutes
    assert spike(usd_before=250_000) and not spike(usd_before=249_999)
    assert spike(age=7 * DAY) and not spike(age=7 * DAY - 1)
    assert spike(since_last=6 * HOUR) and not spike(since_last=6 * HOUR - 1)
    assert not spike(rules=RULES._replace(rise=0.08))


def test_the_rise_is_measured_from_the_last_price_before_the_window():
    past = [(0, 90.0), (90, 100.0), (101, 50.0), (390, 104.0)]
    assert earlier(past, 400) == 100.0                      # not the low inside the window
    assert rise(past, 105.0, 400) == pytest.approx(0.05)
    assert rise([(200, 100.0)], 105.0, 400) is None         # nothing is known from before


def test_later_prices_can_not_change_an_earlier_answer():
    past = [(0, 100.0), (90, 101.0)]
    assert earlier(past, 400) == earlier(past + [(401, 5.0), (900, 7.0)], 400)


@pytest.mark.parametrize("rule, high, price, held, reason", [
    ("target8", 100, 95.0, 1, "STOP"), ("target8", 100, 95.01, 1, None), ("target8", 108, 108.0, 1, "TARGET"), ("target8", 107, 107.9, 3599, None),
    ("target8", 107, 101.0, 3600, "TIME"), ("target4", 104, 104.0, 1, "TARGET"), ("trail8", 100, 92.0, 1, "TRAIL"), ("trail8", 120, 110.4, 1, "TRAIL"),
    ("trail8", 120, 110.5, 1, None), ("trail4", 110, 105.6, 1, "TRAIL"), ("trail4", 100, 97.0, 3600, "TIME"), ("target8", 100, 94.0, 9999, "STOP")])
def test_ways_out(rule, high, price, held, reason):
    assert leave(EXITS[rule], 100.0, high, price, held) == reason


def test_the_first_stop_of_each_way_out():
    assert DEFAULT_EXIT == "target8"
    assert [first_stop(100.0, EXITS[k]) for k in ("target8", "target4", "trail8", "trail4")] == pytest.approx([95, 95, 92, 96])


def test_the_order_book_is_walked_on_both_sides():
    bids, asks = [(99.0, 1.0), (98.0, 10.0)], [(101.0, 1.0), (102.0, 10.0)]
    assert book_cost(bids, asks, 50.5) == pytest.approx(1 - 99 / 101)
    bought = 1 + 102 / 102.0                                # $203: one coin at 101 and one at 102
    assert book_cost(bids, asks, 203.0) == pytest.approx(1 - (99 + 98 * (bought - 1)) / 203)
    assert book_cost(bids, asks, 5_000.0) is None and book_cost([], asks, 50.0) is None and book_cost(bids, [], 50.0) is None


def test_costs_of_both_sides():
    assert after_costs(0.0, 0.0, 0.005) == pytest.approx(0.995 / 1.005 - 1)
    even = break_even(0.003, 0.005)
    assert even == pytest.approx(0.01310, abs=1e-4) and after_costs(even, 0.003, 0.005) == pytest.approx(0)


def test_the_most_to_put_in_loses_exactly_the_allowed_risk_at_the_stop():
    most = at_most(2.5, 5_000, 0.05, 0.003, 0.005)
    assert most * -after_costs(-0.05, 0.003, 0.005) == pytest.approx(2.5) and 40 < most < 41
    assert at_most(2.5, 10, 0.05, 0.003, 0.005) == 10 and at_most(0, 5_000, 0.05, 0, 0) == 0
