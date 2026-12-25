import math

import pytest

from cryptonian.backtest import Result, Trade
from cryptonian.bars import DAY, HOUR
from cryptonian.metrics import (daily_returns, drawdown, longest_losing_streak, probability_of_ruin,
                                sharpe, sortino, summarise)


def trade(net, opened=0, direction=1, funding=0.0, r=None, underlying="ETH"):
    return Trade(underlying, direction, 1, opened, opened + HOUR, 100, 100, 90, net, 0.0, funding, net,
                 net / 10 if r is None else r, "SIGNAL", "x")


def test_drawdown_is_measured_from_the_running_peak():
    assert drawdown([100, 120, 90, 130, 117]) == pytest.approx(0.25)
    assert drawdown([100, 101, 102]) == 0


def test_daily_returns_use_the_last_value_of_each_utc_day():
    eq = [(HOUR, 101), (DAY, 110), (DAY + HOUR, 105), (2 * DAY, 121)]
    assert daily_returns(100, eq) == pytest.approx([0.10, 0.10])


def test_sharpe_and_sortino_by_hand():
    r = [0.01, -0.01, 0.03, 0.01]  # mean 0.01, sample deviation 0.016330
    assert sharpe(r) == pytest.approx(0.01 / 0.0163299 * math.sqrt(365), rel=1e-4)
    # downside deviation: sqrt(0.01^2 / 4) = 0.005
    assert sortino(r) == pytest.approx(2 * math.sqrt(365))


def test_ratios_are_undefined_without_variation():
    assert sharpe([0.0, 0.0, 0.0]) is None and sortino([0.01, 0.02]) is None and sharpe([]) is None


def test_longest_losing_streak():
    assert longest_losing_streak([1, -1, -1, 2, -1, -1, -1, 3]) == 3


def result(trades, equity=None):
    r = Result(1_000.0, ("PROXY",))
    r.trades = trades
    total, r.equity = 1_000.0, []
    for i, t in enumerate(trades):
        total += t.net
        r.equity.append(((i + 1) * DAY, total))
    r.equity = equity or r.equity
    return r


def test_summary_numbers_by_hand():
    s = summarise(result([trade(20, funding=-1), trade(-10), trade(-10), trade(30, direction=-1)]))
    assert s["net_return"] == pytest.approx(0.03)
    assert s["trades"] == 4 and s["longest_losing_streak"] == 2
    assert s["profit_factor"] == pytest.approx(2.5)
    assert s["expectancy_r"] == pytest.approx(0.75)
    assert s["funding"] == pytest.approx(-1)
    assert s["by_direction"]["LONG"]["net"] == pytest.approx(0) and s["by_direction"]["SHORT"]["trades"] == 1
    assert s["data"] == ["PROXY"] and s["kind"] == "BACKTEST"


def test_breakdown_by_year_and_regime():
    s = summarise(result([trade(5, opened=0), trade(7, opened=370 * DAY)]), regime_at=lambda t: "ranging" if t else "stressed")
    assert s["by_year"]["1970"]["net"] == 5 and s["by_year"]["1971"]["net"] == 7
    assert s["by_regime"]["stressed"]["trades"] == 1


def test_no_trades_is_reported_as_nothing_not_as_success():
    s = summarise(result([], equity=[(DAY, 1_000.0)]))
    assert s["trades"] == 0 and s["profit_factor"] is None and s["sharpe"] is None


def test_ruin_is_certain_or_impossible_in_the_extremes():
    assert probability_of_ruin([-0.01] * 20, horizon=50, ruin=0.10) == 1
    assert probability_of_ruin([0.01] * 20, horizon=50, ruin=0.10) == 0
    assert probability_of_ruin([], horizon=50) is None


def test_ruin_matches_the_gamblers_ruin_formula():
    # +1% or -1% with equal odds. Chance of touching a 10% loss from the peak within 60 steps is
    # estimated here by an independent simulation of the same coin.
    import random
    rnd, hits = random.Random(3), 0
    for _ in range(4_000):
        e = peak = 1.0
        for _ in range(60):
            e *= 1 + rnd.choice((0.01, -0.01))
            peak = max(peak, e)
            if e <= peak * 0.9:
                hits += 1
                break
    got = probability_of_ruin([0.01, -0.01] * 50, horizon=60, ruin=0.10, runs=4_000, block=1)
    assert got == pytest.approx(hits / 4_000, abs=0.03)
