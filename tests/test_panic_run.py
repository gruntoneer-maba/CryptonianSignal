"""The whole panic-selling procedure on made-up outcomes, where the right answer is known."""
import random

import pytest

from cryptonian import panic_run as run
from cryptonian import panic_test as pt
from cryptonian.bars import DAY, HOUR
from cryptonian.spike_test import awake, utc

WEEK = 7 * DAY


def market(edge, seed=1, share=0.5, shared=0.05, own=0.05):
    """Half of the weeks have a crash, with 1 to 9 coins in it. All coins of a week share most of their luck."""
    rng, signals, results = random.Random(seed), [], {}
    for monday in range(utc(2020, 2, 3), run.LAST - WEEK, WEEK):
        if rng.random() > share:
            continue
        common = rng.gauss(0, shared)
        for coin in rng.sample(range(80), rng.choice((1, 2, 4, 9))):
            t = monday + rng.randrange(8, 23) * HOUR
            for size in pt.SIZES if rng.random() < 0.8 else pt.SIZES[:1]:
                signals.append(pt.Signal("C%d" % coin, size, t, 1.0, 0.9, 1.2, 6e6))
                for hold in pt.HOLDS:
                    for d in (pt.DELAY, pt.LATE):
                        net = edge(size, hold, t) + common + rng.gauss(0, own)
                        results[("C%d" % coin, size, t, hold, d)] = pt.Result("C%d" % coin, t, 1.0, t + 700.0, 1.0, "TIME", t + float(hold), net, net - 0.012, 0.13)
    return signals, results


def verdict(edge, **kw):
    signals, results = market(edge, **kw)
    return run.evaluate(signals, results, lambda rows: [-0.01] * len(rows), lambda rows: [-0.012] * len(rows))


def numbers(out):
    return [x.number for x in out["lines"] if not x.passed]


def test_an_edge_in_every_year_passes():
    out = verdict(lambda size, hold, t: 0.05)
    assert out["passed"], out["lines"]


def test_costs_without_an_edge_fail_in_every_market():
    assert not any(verdict(lambda *a: -0.012, seed=seed)["passed"] for seed in range(6))


def test_luck_alone_does_not_pass():
    assert not any(verdict(lambda *a: 0.0, seed=seed)["passed"] for seed in range(12))


def test_an_edge_that_ends_before_the_test_years_fails():
    out = verdict(lambda size, hold, t: 0.08 if t < utc(2022) else -0.012)
    assert out["chosen"]["2022"] and not out["passed"]


def test_an_edge_at_one_exact_setting_fails():
    out = verdict(lambda size, hold, t: 0.06 if (size, hold) == pt.SETTINGS[0] else -0.03)
    assert out["chosen"]["2022"] == pt.SETTINGS[0] and 11 in numbers(out)


def test_the_choice_never_sees_the_test_period():
    signals, results = market(lambda *a: 0.03)
    none = lambda rows: [0.0] * len(rows)
    first = run.evaluate(signals, results, none, none)
    border = pt.STEPS[0].learn[1] - pt.TAIL
    changed = {k: v if k[2] < border else v._replace(net=-0.5) for k, v in results.items()}
    assert run.evaluate(signals, changed, none, none)["learned"]["2022"] == first["learned"]["2022"]


def test_the_final_check_period_is_never_opened():
    assert run.END == utc(2026, 7) and run.LAST + pt.LATE + pt.PATIENCE + max(pt.HOLDS) < run.END


def stored(tmp_path, monkeypatch, signals):
    by = {}
    for s in signals:
        by.setdefault(s.coin, []).append(s)
    monkeypatch.setattr(run, "coins", lambda archive: sorted(by))
    store = run.Store(tmp_path)
    for c, v in by.items():
        store.write("signals", c, [v, []])
    return store


def test_counting_comes_first_and_stops_a_run_with_too_few(tmp_path, monkeypatch):
    signals, _ = market(lambda *a: 0.0)
    text, enough = run.count(None, stored(tmp_path / "a", monkeypatch, signals))
    kept = [s for s in signals if s.size == 0.15 and s.t >= utc(2022) and awake(s.t)]
    assert enough and "%d crash weeks, %d signals" % (len({pt.week_of(s.t) for s in kept}), len(kept)) in text
    few = stored(tmp_path / "b", monkeypatch, [s for s in signals if s.t < utc(2022, 10)])
    assert not run.count(None, few)[1]
    with pytest.raises(SystemExit, match="ask the owner"):
        run.follow(None, few)


def test_comparisons_are_averaged_by_week():
    signals, results = market(lambda *a: 0.05)
    seen = []

    def bitcoin(rows):
        seen.extend(rows)
        weeks = sorted(pt.weeks(rows))
        return [0.1 if pt.week_of(r.t) == weeks[0] else 0.0 for r in rows]
    out = run.evaluate(signals, results, bitcoin, lambda rows: [None] * len(rows))
    line = next(x for x in out["lines"] if x.number == 12)
    assert line.found.endswith("against %+.2f%%" % (10 / len(pt.weeks(seen)))) and 13 in numbers(out)


def test_the_report_names_every_setting_and_says_what_it_is():
    signals, results = market(lambda *a: -0.01)
    crashes = [pt.Crash(s.coin, s.size, s.t - 8 * HOUR, 1.0, 1.2, 6e6) for s in signals]
    out = run.evaluate(signals, results, lambda r: [0.0] * len(r), lambda r: [0.0] * len(r))
    text = run.render(out, signals, results, crashes, lambda c, hold: 0.02)
    assert text.startswith("# BACKTEST") and "not real trades" in text and "FAILED" in text and "+2.00%" in text
    assert all(run.name_of(s) in text for s in pt.SETTINGS)
