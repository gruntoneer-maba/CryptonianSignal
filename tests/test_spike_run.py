"""The whole procedure on made-up outcomes, where the right answer is known."""
import random

from cryptonian import spike_run as run
from cryptonian import spike_test as st
from cryptonian.bars import DAY, HOUR
from cryptonian.spikes import EXITS


def market(edge, seed=1, coins=60, every=8 * HOUR, spread=0.06):
    """A spike about every eight hours. `edge` gives the average profit for a setting."""
    rng, spikes, results = random.Random(seed), [], {}
    for i, t in enumerate(range(run.START + DAY, run.END - DAY, every)):
        coin, size, luck = "C%d" % rng.randrange(coins), rng.random(), rng.gauss(0, spread)
        for r in st.RISES:
            if r > 0.05 and size > {0.08: 0.7, 0.12: 0.5}[r]:
                continue
            spikes.append(st.Spike(coin, r, t, 1e6))
        for name in EXITS:
            for d in st.DELAYS:
                net = edge(name, t) + luck + rng.gauss(0, 0.01)
                results[(coin, t, name, d)] = st.Result(coin, t, 1.0, 1.0, "TIME", t + 3700.0, net, net - 0.012)
    return spikes, results


def verdict(edge, **kw):
    return run.evaluate(*market(edge, **kw), lambda pairs: [-0.012] * len(pairs))


def test_an_edge_in_every_year_passes():
    out = verdict(lambda name, t: 0.02)
    assert out["passed"] and all(out["chosen"].values()) and sum(map(len, out["tested"].values())) > 500


def test_costs_without_an_edge_fail_in_every_market():
    for seed in range(8):
        out = verdict(lambda name, t: -0.012, seed=seed)
        assert not out["passed"] and out["chosen"] == {"2024": None, "2025": None, "2026 first half": None}


def test_luck_in_the_learning_years_does_not_pass():
    """No profit and no loss on average: the best of twelve looks good in the learning years, and still fails."""
    assert not any(verdict(lambda name, t: 0.0, seed=seed)["passed"] for seed in range(8))


def test_an_edge_that_ends_before_the_test_years_fails():
    out = verdict(lambda name, t: 0.03 if t < st.utc(2024) else -0.012)
    assert out["chosen"]["2024"] and not out["passed"]


def test_an_edge_at_one_exact_setting_fails():
    out = verdict(lambda name, t: 0.02 if name == "trail8" else -0.012)
    assert out["chosen"]["2024"][1] == "trail8"
    assert [x.number for x in out["lines"] if not x.passed] == [10]


def test_the_choice_never_sees_the_test_period():
    spikes, results = market(lambda name, t: 0.02)
    first = run.evaluate(spikes, results, lambda p: [0.0])["chosen"]["2024"]
    changed = {k: v if v is None or k[1] < st.utc(2024) else v._replace(net=-0.5) for k, v in results.items()}
    assert run.evaluate(spikes, changed, lambda p: [0.0])["chosen"]["2024"] == first


def test_the_final_check_period_is_never_opened():
    assert run.END == st.FINAL[0] == st.utc(2026, 7)


def test_the_report_names_every_setting_and_says_what_it_is():
    spikes, results = market(lambda name, t: -0.012)
    out = run.evaluate(spikes, results, lambda p: [])
    text = run.render(out, spikes, results)
    assert text.startswith("# BACKTEST") and "FAILED" in text and "not real trades" in text
    assert all(text.count(run.name_of(s)) >= 8 for s in st.SETTINGS)
