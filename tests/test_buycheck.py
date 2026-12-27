import json

import pytest

from cryptonian import buycheck as b
from cryptonian import spot
from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.coinbase import CoinbasePublic, DataError
from cryptonian.desk import Desk, Refused
from tests.fakes import FakeCoinbase, spot_product
from tests.test_app import NOW, filled, phone  # noqa: F401

BOOK = {"bids": [(99.9, 100), (99.5, 100), (98.0, 1_000)], "asks": [(100.1, 100), (101, 1_000)]}


@pytest.fixture
def world(filled):  # noqa: F811
    fake, desk = FakeCoinbase(now=NOW), Desk(filled.paths[1])
    fake.spot = [spot_product("PEPE"), spot_product("DUST", usd="900")]
    fake.books = {c + "-USD": BOOK for c in ("PEPE", "DUST")}
    source = CoinbasePublic(fake, clock=lambda: fake.now, sleep=lambda s: None, attempts=1)
    spot.update_list(desk, source, NOW)

    def ask(coin="PEPE", usd=100.0, stop=0.05, read=True, **past):
        if read:
            b.read(desk, source, coin, NOW)
            x = desk.get("check")
            x["past"].update({"day_usd": 5e6, "day": 0.01, "week": 0.02, "usual": 0.03, "since": NOW - 30 * DAY, **past})
            desk.put("check", x)
        return filled("buy_check", coin=coin, usd=usd, stop=stop)
    ask.fake, ask.desk, ask.source, ask.phone = fake, desk, source, filled
    return ask


def test_the_whole_cost_of_a_round_trip_adds_up(world):
    x = world(usd=1_000.0)
    kept = (99.9 / 100.1) * 0.995 / 1.005
    assert x["cost"] == pytest.approx(1_000 * (1 - kept)) and x["fees"] + x["book"] == pytest.approx(x["cost"]) and x["even"] == pytest.approx(1 / kept - 1)
    assert x["lost"] == pytest.approx(1_000 * (1 - 0.95 * kept)) and x["lost_eur"] == pytest.approx(x["lost"] / 1.25) and x["jump_lost"] == pytest.approx(1_000 * (1 - 0.7 * kept))
    assert x["stop_price"] == pytest.approx(95) and x["price"] == pytest.approx(100)


def test_buyers_near_the_price_say_how_easily_it_can_be_sold(world):
    x = world(usd=100.0)
    assert x["near"] == pytest.approx(100 * 99.9 + 100 * 99.5) and x["near_whole"] and x["ease"] == "EASY" and x["bad"] == [] and x["warn"] == []
    assert world(usd=5_000.0)["warn"] == ["COSTLY"]                                    # fewer than ten times the amount
    assert world(usd=20_000.0)["bad"] == ["HARD_TO_SELL"]                              # more than the buyers near the price want
    x = world(usd=1e8)
    assert x["bad"] == ["HARD_TO_SELL"] and x["cost"] is None and x["even"] is None    # more than the whole order book
    assert world(usd=100.0, day_usd=900.0)["warn"] == ["COSTLY"]                       # nearly nobody trades it


@pytest.mark.parametrize("past, stop, code", [
    ({"day": 0.10}, 0.05, "RAN"), ({"week": 0.25}, 0.05, "RAN"), ({"day": None, "week": None}, 0.05, None), ({"day": -0.4}, 0.05, None),
    ({"usual": 0.06}, 0.05, "TIGHT_STOP"), ({"usual": 0.06}, 0.10, None), ({"usual": None}, 0.05, None), ({"since": NOW - 9 * DAY}, 0.05, "YOUNG"), ({"since": None}, 0.05, "YOUNG")])
def test_what_has_happened_already_is_a_warning(world, past, stop, code):
    assert world(stop=stop, **past)["warn"] == ([code] if code else [])


def test_what_stops_a_purchase_comes_first(world):
    world.desk.put("spot.ends", {"ts": NOW, "coins": {"PEPE": {"at": NOW + DAY, "link": None}}})
    world.desk.put("account", {"spot": {"fee": 0.006, "products": {"WIF": ["USDC"]}}})
    x = world()
    assert x["bad"] == ["BARRED", "ENDS"] and x["fee"] == {"share": 0.006, "own": True}


def test_the_limits_of_the_owner_count_the_chosen_stop(world):
    assert world()["most"] is None and "OVER_LIMIT" not in world()["bad"]
    world.desk.change("spot_budget_usd", 2_000, NOW)
    x = world(usd=80.0)
    assert x["most"] * x["lost"] / 80 == pytest.approx(0.0025 * 2_000) and "OVER_LIMIT" not in x["bad"]
    assert world(usd=80.0, stop=0.20)["bad"] == ["OVER_LIMIT"]                         # a wider stop needs a smaller purchase


def test_the_past_is_measured_from_closed_candles_only():
    hours = [Bar(NOW - 30 * DAY + i * HOUR, 100, 102, 98, 100 + (50 if i >= 29 * 24 + 5 else 0), 10) for i in range(30 * 24)]
    x = b.past(hours, 150.0, NOW)
    assert x["day"] == pytest.approx(0.5) and x["week"] == pytest.approx(0.5) and x["month"] == pytest.approx(0.5)
    assert (x["low"], x["high"]) == (98, 150) and x["usual"] == pytest.approx(102 / 98 - 1) and x["since"] == NOW - 30 * DAY
    young = b.past(hours[-30:], 150.0, NOW)
    assert young["day"] == pytest.approx(0.5) and young["week"] is None and young["month"] is None and young["usual"] is None
    empty = b.past([], 5.0, NOW)
    assert empty["day"] is None and empty["low"] == empty["high"] == 5.0 and empty["day_usd"] == 0 and empty["since"] is None


def test_a_reading_belongs_to_one_coin(world):
    assert world(read=False)["seen"] is None
    world("DUST")
    assert world("PEPE", read=False)["seen"] is None and world("DUST", read=False)["seen"] == NOW


def test_wrong_requests_and_a_dead_connection(world):
    for a in ({"coin": "NONE"}, {"coin": "../x"}):
        with pytest.raises(Refused, match="NO_SUCH_COIN"):
            b.read(world.desk, world.source, a["coin"], NOW)
        assert world.phone("buy_check", usd=100.0, stop=0.05, **a) == {"error": "NO_SUCH_COIN"}
    assert world.phone("buy_check", coin="PEPE", usd=0, stop=0.05) == {"error": "BAD_AMOUNT"} and world.phone("buy_check", coin="PEPE", usd=5, stop=0.5) == {"error": "BAD_ENTRY"}
    world.fake.fail = [OSError("down")]
    with pytest.raises(DataError):
        b.read(world.desk, world.source, "PEPE", NOW)
    world.fake.books["PEPE-USD"] = {"bids": [], "asks": [(1, 1)]}
    with pytest.raises(DataError):
        b.read(world.desk, world.source, "PEPE", NOW)
    json.dumps(world("DUST"))
