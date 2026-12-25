"""The Romanian screens translate the strategies' reasons, so a reworded reason must not slip by unnoticed.

app/test/reasons.json holds one example of every sentence, and the app's own tests check that each has a translation.
After rewording one: python -m tests.test_reasons
"""
import json
import re
from pathlib import Path

from cryptonian.backtest import Market, run
from cryptonian.config import DEFAULTS, costs_for
from cryptonian.contracts import CONTRACTS
from cryptonian.funding import ConstantFunding
from cryptonian.margin import MarginModel
from cryptonian.rehearsal import made_up_prices
from cryptonian.strategies import GRIDS, variants

FILE = Path(__file__).parents[1] / "app" / "test" / "reasons.json"
RARE = ("there is a hole in the price history", "close is beyond the trailing stop at 61282.7")


def shape(text):
    return re.sub(r"\d[\d.]*", "#", text)


def examples():
    found = {}
    bars = made_up_prices(("BTC",), 200, 5, trend=0.2)["BTC"]
    for name in GRIDS:
        spec = CONTRACTS["BTC"]
        m = Market(spec, bars, costs_for("BTC", DEFAULTS), ConstantFunding(DEFAULTS["assumed_funding_per_hour"]), MarginModel(0.25, 0.30), "MADE UP", closures=False)
        for s in run([(m, next(variants(name)))], 50_000.0).signals:
            for text in (s.reason, s.against):
                if text:
                    found.setdefault(shape(text), text)
    found.update((shape(x), x) for x in RARE)
    return [found[k] for k in sorted(found)]


def test_every_reason_has_an_example_for_the_translators():
    source = (Path(__file__).parents[1] / "cryptonian" / "strategies.py").read_text()
    assert all(shape(x).split("#")[0] in source for x in RARE)
    assert {shape(x) for x in json.loads(FILE.read_text())} == {shape(x) for x in examples()}


if __name__ == "__main__":
    FILE.write_text(json.dumps(examples(), indent=1) + "\n")
