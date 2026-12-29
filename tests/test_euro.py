"""Dollar figures in euros: the texts of alerts, and the budget that is typed in euros."""
import pytest

from cryptonian import euro, spot
from cryptonian.bars import DAY
from cryptonian.desk import Desk, Refused

NOW = 1_800_000_000


@pytest.fixture
def desk(tmp_path):
    out = Desk(str(tmp_path / "signals.sqlite"))
    out.put("eurusd", {"rate": 1.25, "ts": NOW})
    yield out
    out.close()


def test_a_price_keeps_its_dollar_figure_to_find_it_at_coinbase():
    assert euro.price(50_000, 1.25) == "€40000 ($50000)" and euro.price(0.0637, 1.25) == "€0.05096 ($0.0637)"
    assert euro.price(50_000, None) == "$50000" and euro.price(1.5, None) == "$1.5"


def test_amounts_are_short_and_a_limit_is_rounded_down():
    assert euro.short(1_234_567, None) == "$1.2M" and euro.short(999_700, None) == "$1.0M" and euro.short(52_400, None) == "$52K"
    assert euro.short(1_250_000, 1.25) == "€1.0M" and euro.short(250_000, 1.25) == "€200K"
    assert euro.whole(99.9, 1.25) == "€79" and euro.whole(99.9, None) == "$99"


def test_the_reason_of_a_strategy_names_euros():
    assert euro.reason("close is beyond the trailing stop at 61282.5", 1.25) == "close is beyond the trailing stop at €49026 ($61282.5)"
    assert euro.reason("close 100 is above its 10-candle average, which is above the 50-candle average", 2.0) == "close €50 ($100) is above its 10-candle average, which is above the 50-candle average"


def test_a_budget_typed_in_euros_stays_the_same_when_the_rate_moves(desk):
    desk.change("spot_budget_eur", 800, NOW)
    assert desk.settings(NOW)["spot_budget_usd"] == 1000 and spot.money(desk, NOW, "real")["budget"] == 1000
    desk.put("eurusd", {"rate": 1.5, "ts": NOW})
    assert (desk.settings(NOW)["spot_budget_eur"], desk.settings(NOW)["spot_budget_usd"]) == (800, 1200)


def test_an_older_budget_in_dollars_goes_on_and_is_replaced_by_one_in_euros(desk):
    desk.change("spot_budget_usd", 1000, NOW)
    assert desk.settings(NOW)["spot_budget_eur"] == 800
    desk.change("spot_budget_eur", 900, NOW)                       # more than before, so it waits a day like any looser limit
    assert desk.settings(NOW)["spot_budget_usd"] == 1000 and desk.settings(NOW)["pending"]["spot_budget_eur"]["value"] == 900
    later = desk.settings(NOW + DAY)
    assert later["spot_budget_eur"] == 900 and later["spot_budget_usd"] == 1125 and desk.get("set.spot_budget_usd") is None
    desk.change("spot_budget_eur", 500, NOW + DAY)
    assert desk.settings(NOW + DAY)["spot_budget_usd"] == 625


def test_without_a_rate_nobody_can_tell_whether_a_new_budget_is_larger(tmp_path):
    desk = Desk(str(tmp_path / "x.sqlite"))
    desk.change("spot_budget_usd", 1000, NOW)
    with pytest.raises(Refused, match="NO_EXCHANGE_RATE"):
        desk.change("spot_budget_eur", 5000, NOW)
    desk.close()


def test_the_budget_survives_a_backup(desk, tmp_path):
    desk.change("spot_budget_eur", 800, NOW)
    other = Desk(str(tmp_path / "other.sqlite"))
    other.load_dump(desk.dump(), NOW)
    assert other.settings(NOW)["spot_budget_eur"] == 800
    other.close()
