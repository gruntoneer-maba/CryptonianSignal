"""The whole breakout procedure on made-up outcomes, where the right answer is known."""
import random

import pytest

from cryptonian import breakout_run as run
from cryptonian import breakout_test as bt
from cryptonian.bars import DAY, HOUR
from cryptonian.spike_test import STEPS, awake, utc


def market(edge, seed=1, coins=120, every=14 * HOUR, spread=0.15):
    """A signal about every 14 hours, a third of them large. `edge` gives the average profit for a setting."""
    rng, signals, results = random.Random(seed), [], {}
    for t in range(run.START + DAY, run.LAST - DAY, every):
        coin, luck, usd = "C%d" % rng.randrange(coins), rng.gauss(0, spread), rng.choice((50_000.0, 1e6))
        sizes = bt.SIZES if rng.random() < 0.4 else bt.SIZES[:1]
        signals += [bt.Signal(coin, b, t, 1.0, usd) for b in sizes]
        for stop in bt.STOPS:
            for d in (bt.DELAY, bt.LATE):
                net = edge(stop, "busy" if usd > 1e5 else "thin", t) + luck + rng.gauss(0, 0.01)
                results[(coin, t, stop, d)] = bt.Result(coin, t, 1.0, t + 700.0, 1.0, "TIME", t + 5.0 * DAY, net, net - 0.012)
    return signals, results


def verdict(edge, **kw):
    signals, results = market(edge, **kw)
    return run.evaluate(signals, results, lambda pairs: [-0.01] * len(pairs), lambda pairs: [-0.012] * len(pairs))


def numbers(out):
    return [x.number for x in out["lines"] if not x.passed]


def test_an_edge_in_every_year_passes():
    out = verdict(lambda stop, g, t: 0.05)
    assert out["passed"], out["lines"]


def test_costs_without_an_edge_fail_in_every_market():
    for seed in range(8):
        assert not verdict(lambda stop, g, t: -0.012, seed=seed)["passed"]


def test_luck_alone_does_not_pass():
    assert not any(verdict(lambda stop, g, t: 0.0, seed=seed)["passed"] for seed in range(12))


def test_an_edge_that_ends_before_the_test_years_fails():
    out = verdict(lambda stop, g, t: 0.08 if t < utc(2024) else -0.012)
    assert out["chosen"]["2024"] and not out["passed"]


def test_an_edge_at_one_exact_stop_fails():
    out = verdict(lambda stop, g, t: 0.06 if stop == 0.15 else -0.02)
    assert out["chosen"]["2024"][1] == 0.15 and 10 in numbers(out)


def test_an_edge_in_busy_coins_only_is_found_there():
    out = verdict(lambda stop, g, t: 0.05 if g == "busy" else -0.05)
    assert {s[2] for s in out["chosen"].values()} == {"busy"} and out["passed"]


def test_the_choice_never_sees_the_test_period():
    signals, results = market(lambda stop, g, t: 0.03)
    none = lambda pairs: [0.0]
    first = run.evaluate(signals, results, none, none)
    changed = {k: v if k[1] < utc(2024) else v._replace(net=-0.5) for k, v in results.items()}
    assert run.evaluate(signals, changed, none, none)["chosen"]["2024"] == first["chosen"]["2024"]
    border = STEPS[0].learn[1] - bt.TAIL                      # nor trades that could reach into it
    changed = {k: v if k[1] < border else v._replace(net=-0.5) for k, v in results.items()}
    assert run.evaluate(signals, changed, none, none)["learned"]["2024"] == first["learned"]["2024"]


def test_the_final_check_period_is_never_opened():
    assert run.END == utc(2026, 7) and run.LAST + bt.LATE + bt.PATIENCE + bt.LONGEST < run.END


def test_counting_comes_first_and_stops_a_run_with_too_few(tmp_path, monkeypatch):
    signals, _ = market(lambda *a: 0.0)
    by = {}
    for s in signals:
        by.setdefault(s.coin, []).append(s)
    monkeypatch.setattr(run, "names", lambda archive: sorted(by))
    store = run.Store(tmp_path)
    for c, v in by.items():
        store.write("signals", c, v)
    text, enough = run.count(None, store)
    want = [s for s in signals if s.size == 0.10 and s.group == "thin" and STEPS[0].test[0] <= s.t < STEPS[0].test[1] and awake(s.t)]
    assert enough and "+10%%, thin coins: %d" % len(want) in text
    for c, v in by.items():
        store.write("signals", c, v[:1])
    assert not run.count(None, store)[1]
    with pytest.raises(SystemExit, match="ask the owner"):
        run.follow(None, store)


def test_home_is_left_out(tmp_path, monkeypatch):
    monkeypatch.setattr(run, "coins", lambda archive: ["AAA", "HOME"])
    assert run.names(None) == ["AAA"]


def test_the_report_names_every_setting_and_says_what_it_is():
    signals, results = market(lambda stop, g, t: -0.01)
    text = run.render(run.evaluate(signals, results, lambda p: [0.0], lambda p: [0.0]), signals, results)
    assert text.startswith("# BACKTEST") and "not real trades" in text and "FAILED" in text
    assert all(run.name_of(s) in text for s in bt.SETTINGS)
