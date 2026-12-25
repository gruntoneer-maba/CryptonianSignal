import pytest

from cryptonian.bars import HOUR, Bar
from cryptonian.health import blocking, check_contract, check_live, check_series
from tests.specs import BTC

START = 1_767_571_200  # Monday 2026-01-05 00:00 UTC


def series(n, price=100.0, skip=()):
    return [Bar(START + i * HOUR, price, price + 1, price - 1, price, 5.0) for i in range(n) if i not in skip]


def codes(issues):
    return [i.code for i in issues]


def test_clean_series_has_no_issues():
    assert check_series(series(48), HOUR) == []


def test_gap_is_reported_with_its_length():
    issues = check_series(series(48, skip=(10, 11)), HOUR)
    assert codes(issues) == ["GAP"]
    assert (issues[0].start, issues[0].end, issues[0].blocking) == (START + 10 * HOUR, START + 12 * HOUR, True)


def test_weekly_closure_is_expected_not_a_fault():
    closed = 4 * 24 + 22  # Friday 22:00 UTC in January
    issues = check_series(series(130, skip=(closed,)), HOUR)
    assert codes(issues) == ["SCHEDULED_CLOSURE"] and not issues[0].blocking


def test_gap_longer_than_the_closure_is_a_fault():
    closed = 4 * 24 + 22
    assert "GAP" in codes(check_series(series(130, skip=(closed, closed + 1)), HOUR))


def test_spot_has_no_scheduled_closure():
    closed = 4 * 24 + 22
    assert codes(check_series(series(130, skip=(closed,)), HOUR, closures=False)) == ["GAP"]


@pytest.mark.parametrize("bad,code", [
    (Bar(START + 5 * HOUR, 100, 99, 98, 100, 1), "BAD_CANDLE"),       # high below open
    (Bar(START + 5 * HOUR, 100, 101, 0, 100, 1), "BAD_CANDLE"),       # zero price
    (Bar(START + 5 * HOUR, 100, float("nan"), 99, 100, 1), "BAD_CANDLE"),
    (Bar(START + 5 * HOUR, 100, 101, 99, 100, -1), "BAD_CANDLE"),
    (Bar(START + 5 * HOUR, 100, 160, 99, 100, 1), "BAD_TICK"),        # 60% spike
])
def test_bad_values_are_caught(bad, code):
    s = series(10)
    s[5] = bad
    assert code in codes(blocking(check_series(s, HOUR)))


def test_duplicates_and_disorder_are_caught():
    s = series(5)
    assert "DUPLICATE" in codes(check_series(s[:3] + [s[2]] + s[3:], HOUR))
    assert "OUT_OF_ORDER" in codes(check_series([s[1], s[0]], HOUR))


def test_misaligned_start_is_caught():
    assert "MISALIGNED" in codes(check_series([Bar(START + 60, 1, 1, 1, 1, 1)], HOUR))


def test_large_difference_from_the_reference_is_a_bad_tick():
    ref = series(10)
    s = series(10)
    s[4] = Bar(s[4].start, 100, 106, 99, 105, 1)
    assert codes(check_series(s, HOUR, reference=ref)) == ["REFERENCE_MISMATCH"]


def test_zero_volume_is_a_warning_only():
    s = series(5)
    s[2] = s[2]._replace(volume=0)
    issues = check_series(s, HOUR)
    assert codes(issues) == ["ZERO_VOLUME"] and blocking(issues) == []


def test_live_feed_older_than_the_limit_is_stale():
    assert codes(check_live(last_seen=1_000, now=1_181, max_age=180)) == ["STALE"]
    assert check_live(last_seen=1_000, now=1_180, max_age=180) == []


def test_clock_drift_blocks_signals():
    assert codes(check_live(last_seen=1_000, now=1_000, max_age=180, server_time=1_010)) == ["CLOCK_DRIFT"]


def test_contract_change_blocks_signals():
    live = {"product_id": BTC.product_id, "size": 0.01, "tick": 1.0, "currency": "USD", "underlying": "BTC", "tradable": True}
    issues = check_contract(BTC, live)
    assert codes(issues) == ["CONTRACT_CHANGED"] and "tick" in issues[0].detail
    assert check_contract(BTC, dict(live, tick=5.0)) == []
    assert codes(check_contract(BTC, dict(live, tick=5.0, tradable=False))) == ["NOT_TRADABLE"]
