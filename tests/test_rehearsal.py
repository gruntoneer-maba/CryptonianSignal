import statistics

import pytest

from cryptonian.bars import HOUR, resample
from cryptonian.cli import main
from cryptonian.health import blocking, check_series
from cryptonian.rehearsal import made_up_prices, rehearse


def test_made_up_prices_are_repeatable_valid_and_related():
    a = made_up_prices(["BTC", "ETH"], days=400, seed=1)
    assert a == made_up_prices(["BTC", "ETH"], days=400, seed=1)
    assert a != made_up_prices(["BTC", "ETH"], days=400, seed=2)
    assert all(len(v) == 400 * 24 and blocking(check_series(v, HOUR, closures=False)) == [] for v in a.values())
    x, y = ([q.close / p.close - 1 for p, q in zip(d, d[1:])] for d in (resample(v, 24 * HOUR, 1 << 60) for v in a.values()))
    mx, my = statistics.fmean(x), statistics.fmean(y)
    together = sum((p - mx) * (q - my) for p, q in zip(x, y)) / len(x)
    assert together / statistics.pstdev(x) / statistics.pstdev(y) > 0.6


def test_made_up_prices_have_no_drift():
    ends = [made_up_prices(["BTC"], days=60, seed=s)["BTC"][-1].close / 50_000 for s in range(60)]
    assert statistics.fmean(ends) == pytest.approx(1.0, abs=0.12)


def test_rehearsal_reports_every_requested_setting():
    rows = rehearse(["B-breakout"], days=230, seeds=[1])
    assert len(rows) == 12 and all(r["liquidations"] == 0 for r in rows)
    assert sum(r["longs"] + r["shorts"] for r in rows) == sum(r["trades"] for r in rows) > 0


def test_the_command_says_that_the_prices_are_made_up(capsys):
    assert main(["rehearse", "--days", "210", "--seeds", "1", "--only", "B-breakout", "--workers", "1"]) == 0
    out = capsys.readouterr().out
    assert "MADE-UP PRICES" in out and out.count("B-breakout") == 12
