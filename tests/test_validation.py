import pytest

from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.validation import (ExperimentLog, Holdout, HoldoutUsed, deflated_sharpe, neighbour_share, split,
                                   walk_forward)


def bars(n):
    return [Bar(i * HOUR, 1, 1, 1, 1, 1) for i in range(n)]


def test_split_is_chronological_and_complete():
    a, b, c = split(bars(100), (0.6, 0.2, 0.2))
    assert [len(a), len(b), len(c)] == [60, 20, 20]
    assert a[-1].start < b[0].start < c[0].start


def test_walk_forward_tests_only_on_later_data_with_a_gap_between():
    w = walk_forward(0, 100 * DAY, train=40 * DAY, test=20 * DAY, embargo=2 * DAY)
    assert w[0] == ((0, 40 * DAY), (42 * DAY, 62 * DAY))
    assert w[1] == ((20 * DAY, 60 * DAY), (62 * DAY, 82 * DAY))
    assert len(w) == 2  # a third test window would run past the end
    assert all(tr[1] <= te[0] for tr, te in w)


def test_holdout_is_hidden_from_research_and_opens_once(tmp_path):
    h = Holdout(start=80 * HOUR, ledger=tmp_path / "h.json")
    assert h.research(bars(100))[-1].start == 79 * HOUR
    assert len(h.open(bars(100), "strategy-A v1", now=5)) == 100
    again = Holdout(start=80 * HOUR, ledger=tmp_path / "h.json")  # a new process remembers
    with pytest.raises(HoldoutUsed):
        again.open(bars(100), "strategy-B", now=6)


def test_moving_the_holdout_after_use_is_refused(tmp_path):
    Holdout(80 * HOUR, tmp_path / "h.json").open(bars(100), "A", now=5)
    with pytest.raises(HoldoutUsed):
        Holdout(90 * HOUR, tmp_path / "h.json").open(bars(100), "A", now=6)


def test_experiments_count_each_variant_once(tmp_path):
    log = ExperimentLog(tmp_path / "e.sqlite")
    log.record("trend", {"n": 10}, "PROXY BTC", 0.05, now=1)
    log.record("trend", {"n": 20}, "PROXY BTC", 0.01, now=2)
    log.record("trend", {"n": 10}, "PROXY BTC", 0.05, now=3)  # a repeat is not a new idea
    log.record("breakout", {"n": 10}, "PROXY BTC", 0.02, now=4)
    assert log.trials() == 3
    assert sorted(log.sharpes()) == [0.01, 0.02, 0.05]


def test_deflated_sharpe_matches_the_published_example():
    # Bailey and Lopez de Prado, "The Deflated Sharpe Ratio" (2014), numerical example:
    # annual Sharpe 2.5, 1,250 days, 100 trials with variance 1/2, skew -3, kurtosis 10 -> 0.9004.
    p = deflated_sharpe(2.5 / 250 ** 0.5, observations=1250, skew=-3, kurtosis=10, trials=100,
                        trial_variance=0.5 / 250)
    assert p == pytest.approx(0.9004, abs=0.001)


def test_more_trials_make_the_same_result_less_convincing():
    kw = dict(observations=1250, skew=0, kurtosis=3, trial_variance=0.5 / 250)
    assert deflated_sharpe(0.12, trials=1, **kw) > deflated_sharpe(0.12, trials=10, **kw) > deflated_sharpe(0.12, trials=500, **kw)


def test_isolated_best_setting_is_exposed():
    grid = {"fast": [10, 20, 30], "slow": [50, 100, 150]}
    lonely = {(f, s): -1.0 for f in grid["fast"] for s in grid["slow"]}
    lonely[(20, 100)] = 5.0
    assert neighbour_share(lonely, grid, (20, 100)) == 0
    plateau = {k: 1.0 for k in lonely}
    assert neighbour_share(plateau, grid, (20, 100)) == 1
    assert neighbour_share({**plateau, (10, 50): -1.0}, grid, (10, 100)) == pytest.approx(2 / 3)
