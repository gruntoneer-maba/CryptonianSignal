import random

import pytest

from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.proxy import compare
from cryptonian.regime import classify
from cryptonian.rolls import continuous
from tests.specs import BTC


def path(n, step, seed=1, noise=0.0, start=1_000.0, width=0.002):
    rnd, p, out = random.Random(seed), start, []
    for i in range(n):
        c = p * (1 + step + rnd.gauss(0, noise))
        out.append(Bar(i * DAY, p, max(p, c) * (1 + width), min(p, c) * (1 - width), c, 1))
        p = c
    return out


def test_steady_rise_is_trending_and_noise_is_ranging():
    assert classify(path(250, 0.01, noise=0.001))[-1] == "trending"
    zigzag = [Bar(i * DAY, 100, 102, 98, 101 if i % 2 else 99, 1) for i in range(250)]
    assert classify(zigzag)[-1] == "ranging"


def test_volatility_far_above_its_own_history_is_stressed():
    calm = path(240, 0.0, noise=0.005)
    wild = [b._replace(start=b.start + 240 * DAY) for b in path(15, 0.0, noise=0.08, start=calm[-1].close)]
    assert classify(calm + wild)[-1] == "stressed"


def test_regime_labels_never_change_when_later_candles_arrive():
    bars = path(300, 0.0, noise=0.03)
    full = classify(bars)
    assert all(classify(bars[:k]) == full[:k] for k in range(1, 300, 13))


def test_regime_is_unknown_without_enough_history():
    assert classify(path(5, 0))[-1] == "unknown"


def test_proxy_comparison_measures_basis_and_matching_returns():
    spot = [Bar(i * HOUR, 0, 0, 0, 100 * 1.01 ** (i % 3), 1) for i in range(50)]
    fut = [b._replace(close=b.close * 1.001) for b in spot]
    c = compare(fut, spot, HOUR)
    assert c["return_correlation"] == pytest.approx(1)
    assert c["basis_bps_median"] == pytest.approx(10)
    assert c["return_difference_bps_mean"] == pytest.approx(0, abs=1e-6)
    assert c["bars_compared"] == 50


def test_proxy_comparison_ignores_returns_across_a_gap():
    spot = [Bar(i * HOUR, 0, 0, 0, c, 1) for i, c in enumerate([100, 101, 102, 103, 104])]
    fut = [spot[0], spot[1], spot[4]]
    assert compare(fut, spot, HOUR)["returns_compared"] == 1


def _contract(price, first, last):
    return [Bar(i * HOUR, price, price, price, price, 1) for i in range(first, last)]


def test_rolling_into_a_dearer_contract_is_not_a_profit():
    jan, feb = _contract(100, 0, 100), _contract(102, 50, 200)
    series, rolls = continuous([(100 * HOUR, jan), (200 * HOUR, feb)], roll_before=10 * HOUR)
    assert rolls == [90 * HOUR]
    assert series[0].close == pytest.approx(series[-1].close) == pytest.approx(102)
    assert [b.start for b in series] == [i * HOUR for i in range(200)]


def test_real_moves_survive_the_roll_adjustment():
    jan = [Bar(i * HOUR, 0, 0, 0, 100 + i, 1) for i in range(100)]
    feb = [Bar(i * HOUR, 0, 0, 0, (100 + i) * 1.02, 1) for i in range(50, 200)]
    series, _ = continuous([(100 * HOUR, jan), (200 * HOUR, feb)], roll_before=10 * HOUR)
    assert series[95].close / series[85].close == pytest.approx(195 / 185)


def test_roll_without_overlapping_prices_is_refused():
    with pytest.raises(ValueError):
        continuous([(100 * HOUR, _contract(100, 0, 100)), (200 * HOUR, _contract(102, 95, 200))], roll_before=10 * HOUR)
