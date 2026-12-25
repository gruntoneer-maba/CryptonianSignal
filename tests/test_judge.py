"""The 16 approved checks, each shown to pass and to fail."""
from dataclasses import replace

import pytest

from cryptonian import judge
from cryptonian.backtest import Held, Result, Trade
from cryptonian.bars import DAY, HOUR
from cryptonian.judge import Evidence
from tests.sim import BTC, ETH, FREE, MARGIN

YEAR = 365 * DAY


def year(n, rs, coins=("BTC", "ETH"), start_equity=50_000.0, both=True):
    """One test year with equally spaced trades that make `rs` times a planned loss of 100."""
    r, equity, t0 = Result(start_equity, ("TEST",)), start_equity, n * YEAR
    at = {}
    for i, x in enumerate(rs):
        closed = t0 + (i + 1) * (YEAR // (len(rs) + 1)) // HOUR * HOUR
        r.trades.append(Trade(coins[i % len(coins)], -1 if both and i % 4 > 1 else 1, 1, closed - 9 * HOUR, closed, 1.0, 1.0, 1.0,
                              x * 100, 0.0, 0.0, x * 100, x, "TEST", ""))
        at[closed] = x * 100
    for h in range(1, YEAR // HOUR + 1):
        equity += at.get(t0 + h * HOUR, 0.0)
        r.equity.append((t0 + h * HOUR, equity))
    return r


GOOD_YEAR = [1.5, 1.5, -1.0, 1.5, -1.0, 1.5, 1.5, -1.0] * 5      # 40 trades, +0.56 each


@pytest.fixture(scope="module")
def good():
    runs = [year(n, GOOD_YEAR) for n in range(6)]
    return Evidence(runs=runs, doubled=runs, trial_sharpes=[0.001 * (i % 7) for i in range(48)], trials=48,
                    benchmarks={"cash": 0.0, "spot BTC": 0.5, "simple trend": 0.4}, neighbours=0.75)


def result(checks, rule):
    return next(c for c in checks if c.rule == rule)


def test_a_clearly_good_record_passes_lines_1_to_12(good):
    checks = judge.lines_1_to_12(good)
    assert [c.rule for c in checks] == list(range(1, 13))
    assert [c.rule for c in checks if not c.passed] == []


def change_run(e, k=0, **kw):
    return replace(e, runs=[replace(r, **kw) if i == k else r for i, r in enumerate(e.runs)])


def test_line_1_any_liquidation_fails(good):
    assert not result(judge.lines_1_to_12(change_run(good, liquidations=1)), 1).passed
    doubled = [replace(good.runs[0], liquidations=1)] + good.runs[1:]
    assert not result(judge.lines_1_to_12(replace(good, doubled=doubled)), 1).passed


@pytest.mark.parametrize("contracts,passed", [(33, True), (34, False)])
def test_line_2_a_30_percent_gap_may_cost_10_percent_and_no_more(good, contracts, passed):
    # 0.01 BTC at 50,000 is 500 dollars, so 33 contracts on 50,000 are 0.33x: a 30% gap costs 9.9%.
    held = (5 * HOUR, 50_000.0, (Held(BTC, 1, contracts, 50_000.0, MARGIN, FREE),))
    assert result(judge.lines_1_to_12(change_run(good, exposure=[held])), 2).passed is passed


def test_line_3_needs_a_profit_at_doubled_costs_too(good):
    poor = [year(n, [-0.1] * 40) for n in range(6)]
    assert not result(judge.lines_1_to_12(replace(good, doubled=poor)), 3).passed


@pytest.mark.parametrize("win,rule4,rule5", [(1.25, True, True), (1.15, False, False), (1.21, True, True)])
def test_lines_4_and_5_expectancy_and_profit_factor(good, win, rule4, rule5):
    checks = judge.lines_1_to_12(replace(good, runs=[year(n, [win, -1.0] * 20) for n in range(6)]))
    assert (result(checks, 4).passed, result(checks, 5).passed) == (rule4, rule5)


def test_line_6_counts_trades_in_total_and_in_each_direction(good):
    few = [year(n, GOOD_YEAR[:16]) for n in range(6)]                 # 96 trades
    assert not result(judge.lines_1_to_12(replace(good, runs=few)), 6).passed
    longs = [year(n, GOOD_YEAR, both=False) for n in range(6)]
    assert not result(judge.lines_1_to_12(replace(good, runs=longs)), 6).passed
    assert result(judge.lines_1_to_12(replace(good, runs=longs, directions=(1,))), 6).passed


def test_line_7_more_attempts_raise_the_bar(good):
    weak = [year(n, [1.45, -1.0] * 20) for n in range(6)]
    spread = [0.03 * (i % 5) for i in range(48)]
    assert result(judge.lines_1_to_12(replace(good, runs=weak, trials=1, trial_sharpes=spread)), 7).passed
    assert not result(judge.lines_1_to_12(replace(good, runs=weak, trial_sharpes=spread)), 7).passed


def test_line_7_two_ways_to_measure_luck():
    # Attempts that differ a lot, for example because one idea works and another does not.
    values = judge.returns([year(n, [1.65, -1.0] * 20) for n in range(6)])
    mixed = [0.03 * (i % 5) for i in range(24)]
    published, no_edge = (judge.deflated(values, mixed, 24, luck=k) for k in ("published", "no edge"))
    assert published < 0.95 < no_edge
    # The second way does not depend on how different the attempts are, only on how many there were.
    assert no_edge == judge.deflated(values, [0.0] * 24, 24, luck="no edge") > judge.deflated(values, mixed, 5_000, luck="no edge")
    assert judge.LUCK == "no edge"        # chosen by the owner before any real price was used


@pytest.mark.parametrize("name", ["cash", "spot BTC", "simple trend"])
def test_line_8_must_beat_every_benchmark(good, name):
    better = dict(good.benchmarks, **{name: 50.0})
    assert not result(judge.lines_1_to_12(replace(good, benchmarks=better)), 8).passed
    assert not result(judge.lines_1_to_12(replace(good, benchmarks=dict(good.benchmarks, **{name: None}))), 8).passed


def test_line_9_the_drawdown_is_measured_across_years(good):
    # Each year alone falls 6%, but the two falls follow each other.
    bad = [year(0, [-1.0] * 30), year(1, [-1.0] * 30)] + good.runs[2:]
    assert not result(judge.lines_1_to_12(replace(good, runs=bad)), 9).passed


def test_line_10_a_likely_ruin_fails(good):
    wild = [year(n, ([9.0] * 5 + [-8.0] * 5) * 4) for n in range(6)]
    assert not result(judge.lines_1_to_12(replace(good, runs=wild)), 10).passed


def test_line_11_neighbours(good):
    assert result(judge.lines_1_to_12(replace(good, neighbours=0.70)), 11).passed
    assert not result(judge.lines_1_to_12(replace(good, neighbours=0.69)), 11).passed


def test_line_12_profit_must_be_spread_over_the_years(good):
    one = [year(0, [2.0] * 40)] + [year(n, [1.1, -1.0] * 20) for n in range(1, 6)]
    assert not result(judge.lines_1_to_12(replace(good, runs=one)), 12).passed
    half = [year(n, GOOD_YEAR) if n % 2 else year(n, [-0.1] * 40) for n in range(6)]  # 3 good years of 6
    assert not result(judge.lines_1_to_12(replace(good, runs=half)), 12).passed


def test_no_trades_at_all_fails_without_an_error(good):
    empty = [year(n, []) for n in range(6)]
    checks = judge.lines_1_to_12(replace(good, runs=empty, doubled=empty))
    assert not any(result(checks, n).passed for n in (3, 4, 5, 6, 7, 8, 10, 12))


COINS = ("BTC", "ETH", "SOL", "XRP")


def test_line_13_profit_must_be_spread_over_the_coins():
    even = [year(n, [0.5] * 40, coins=COINS) for n in range(6)]
    assert judge.line_13(even, COINS).passed
    assert not judge.line_13(even, COINS + ("ZEC", "SUI", "AAVE")).passed         # 4 of 7 is 57%
    assert not judge.line_13([year(n, [0.5, 0.5], coins=("BTC", "ETH")) for n in range(6)], ("BTC", "ETH")).passed
    losing_eth = [year(n, [0.5, -0.1, 0.5, 0.5], coins=COINS) for n in range(6)]
    assert not judge.line_13(losing_eth, COINS).passed


def test_line_14_stress(good):
    assert judge.line_14(good.runs).passed
    assert not judge.line_14([year(n, [-0.1] * 40) for n in range(6)]).passed
    assert not judge.line_14([replace(good.runs[0], liquidations=1)] + good.runs[1:]).passed


def test_line_15_confirmation_must_be_profitable_and_as_expected():
    past = GOOD_YEAR * 6
    assert judge.line_15(year(7, GOOD_YEAR), past).passed
    assert not judge.line_15(year(7, [0.05] * 40), past).passed      # profitable, but far below the range
    assert not judge.line_15(year(7, [1.5] * 40), past).passed       # suspiciously good also fails, as approved
    assert not judge.line_15(year(7, []), past).passed


def test_the_expected_range_is_wider_when_good_and_bad_trades_come_in_spells():
    mixed, spells = [1.0, -1.0] * 100, ([1.0] * 20 + [-1.0] * 20) * 5
    (a, b), (c, d) = judge.expected_range(mixed, 40), judge.expected_range(spells, 40)
    assert d - c > 2 * (b - a)
    assert judge.expected_range(mixed, 40) == (a, b)


def test_line_16_holdout():
    past = GOOD_YEAR * 6
    assert judge.line_16(year(7, [1.5] * 40), past).passed
    assert not judge.line_16(year(7, [-0.5] * 40), past).passed
    assert not judge.line_16(replace(year(7, GOOD_YEAR), liquidations=1), past).passed


def test_the_thresholds_are_the_approved_ones():
    assert judge.LIMITS == {
        "gap": 0.30, "gap_loss": 0.10, "expectancy_r": 0.10, "profit_factor": 1.2, "trades": 100, "per_direction": 40,
        "deflated_sharpe": 0.95, "drawdown": 0.10, "ruin": 0.05, "ruin_trades": 100, "neighbours": 0.70,
        "good_years": 0.60, "best_year": 0.50, "good_coins": 0.60, "best_coin": 1 / 3,
        "outages": 50, "outage_hours": 4, "spike_rate": 0.001, "spike_hours": 24}
