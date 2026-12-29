import pytest

from cryptonian import spot, stops, watch
from cryptonian.bars import DAY
from cryptonian.coinbase import CoinbasePublic
from cryptonian.desk import Desk, Refused
from cryptonian.store import Store
from tests.fakes import FakeCoinbase, spot_product
from tests.test_app import NOW, filled, phone  # noqa: F401
from tests.test_fast import World

WORDS = watch.Phone("en", "UTC")


@pytest.fixture
def world(filled):  # noqa: F811
    fake, desk = FakeCoinbase(now=NOW), Desk(filled.paths[1])
    fake.spot = [spot_product("PEPE"), spot_product("SOL"), spot_product("DUST", usd="900")]
    source = CoinbasePublic(fake, clock=lambda: fake.now, sleep=lambda s: None, attempts=1)
    spot.update_list(desk, source, NOW)
    coins = [{"coin": c, "amount": n, "price": p, "currency": "USD"} for c, n, p in (("PEPE", 1.0, 100.0), ("SOL", 3.0, 100.0), ("ODD", 5.0, 9.0), ("DUST", 0.001, 100.0), ("NOPRICE", 1.0, None))]
    desk.put("account", {"connected": NOW, "ts": NOW, "cash": [["USD", 5.0]], "coins": coins, "missing": {}, "futures": None})
    return fake, desk, source


def look(world, now):
    fake, desk, source = world
    fake.now = now
    return stops.check(desk, source, now, lambda: False)


def trade(fake, coin, *bars):
    fake.bars[coin + "-USD"] = [(t, low, close, close, close, 1) for t, low, close in bars]


def test_every_coin_of_some_value_is_offered_a_stop_once(world):
    _, desk, _ = world
    assert stops.offer(desk, NOW) == ["SOL", "PEPE"] and stops.offer(desk, NOW) == []       # ODD can't be priced in dollars, the others are crumbs or unknown
    stops.change(desk, "SOL", 90.0, NOW)
    v = stops.view(desk, NOW, False)
    assert v["bare"] == ["PEPE"] and [r["coin"] for r in v["rows"]] == ["SOL", "PEPE", "ODD"]
    assert v["rows"][0]["falls"] == pytest.approx(0.1 * 300 / 1.25) and v["rows"][1]["stop"] is None and v["rows"][2]["price"] is None


def test_a_dip_between_two_looks_is_told_once(world):
    fake, desk, _ = world
    stops.change(desk, "SOL", 90.0, NOW)
    trade(fake, "SOL", (NOW + 60, 95, 96), (NOW + 120, 91, 97))
    assert look(world, NOW + 600) == []
    trade(fake, "SOL", (NOW + 660, 89.9, 97))
    (coin, s, price), = look(world, NOW + 1200)
    assert (coin, s["price"], price) == ("SOL", 90.0, 97) and stops.view(desk, NOW, False)["rows"][0]["stop"]["hit"] == NOW + 1200
    assert look(world, NOW + 1800) == []


def test_what_happened_before_the_stop_was_set_does_not_count(world):
    fake, desk, _ = world
    trade(fake, "SOL", (NOW // 60 * 60, 80, 100))
    stops.change(desk, "SOL", 90.0, NOW)
    assert look(world, NOW + 30) == []


def test_after_a_lost_connection_the_missed_minutes_are_read(world):
    fake, desk, _ = world
    stops.change(desk, "SOL", 90.0, NOW)
    trade(fake, "SOL", (NOW + 60, 95, 95), (NOW + 900, 85, 95), (NOW + 3000, 94, 95))
    fake.fail = [OSError("down")]
    assert look(world, NOW + 1200) == [] and len(look(world, NOW + 3600)) == 1


def test_raising_is_instant_and_lowering_takes_a_day(world):
    _, desk, _ = world
    stops.change(desk, "SOL", 80.0, NOW)
    assert stops.change(desk, "SOL", 70.0, NOW + 60) == {"waits_until": None}                 # a typing error
    later = NOW + 3600
    assert stops.change(desk, "SOL", 90.0, later) == {"waits_until": None} and stops.known(desk, later)["SOL"]["price"] == 90
    late = later + 3600
    assert stops.change(desk, "SOL", 60.0, late) == {"waits_until": late + DAY} and stops.known(desk, late)["SOL"]["price"] == 90
    assert stops.known(desk, late + DAY)["SOL"]["price"] == 60
    end = late + DAY + 3600
    assert stops.change(desk, "SOL", None, end)["waits_until"] == end + DAY and "SOL" in stops.known(desk, end) and "SOL" not in stops.known(desk, end + DAY)
    assert stops.change(desk, "SOL", None, end + 2 * DAY) == {"waits_until": None}


def test_raising_a_stop_cancels_a_lower_one_that_waits(world):
    _, desk, _ = world
    stops.change(desk, "SOL", 80.0, NOW)
    stops.change(desk, "SOL", 60.0, NOW + 3600)
    stops.change(desk, "SOL", 85.0, NOW + 7200)
    assert stops.known(desk, NOW + 3 * DAY)["SOL"]["price"] == 85


def test_a_coin_that_was_sold_can_be_forgotten_at_once(world):
    _, desk, _ = world
    stops.change(desk, "SOL", 80.0, NOW)
    desk.put("account", dict(desk.get("account"), coins=[]))
    row, = stops.view(desk, NOW, False)["rows"]
    assert not row["owned"] and stops.change(desk, "SOL", None, NOW + 9999) == {"waits_until": None} and stops.known(desk, NOW) == {}


@pytest.mark.parametrize("coin, price, code", [("NONE", 1.0, "NO_SUCH_COIN"), ("SOL", 100.0, "STOP_NOT_BELOW"), ("SOL", 0, "STOP_NOT_BELOW"), ("SOL", True, "STOP_NOT_BELOW"), ("SOL", "9", "STOP_NOT_BELOW")])
def test_impossible_stops_are_refused(world, coin, price, code):
    with pytest.raises(Refused, match=code):
        stops.change(world[1], coin, price, NOW)


def test_the_round_after_recording_tells_and_offers(world, filled):  # noqa: F811
    fake, desk, source = world
    stops.change(desk, "SOL", 90.0, NOW)
    trade(fake, "SOL", (NOW + 60, 88, 89))
    fake.now = NOW + 600
    told = watch.look(Store(filled.paths[0]), desk, source, WORDS, clock=lambda: NOW + 600)["alerts"]
    mine = {a["title"]: a for a in told}
    assert "Price €71.2 ($89), your stop €72 ($90)." in mine["SOL has reached your stop"]["body"] and mine["SOL has reached your stop"]["route"] == "stops"
    assert "PEPE" in mine["No stop alert for these coins"]["body"] and "SOL" not in mine["No stop alert for these coins"]["body"]
    again = watch.look(Store(filled.paths[0]), desk, source, WORDS, clock=lambda: NOW + 1200)["alerts"]
    assert not [a for a in again if a["route"] == "stops"]


def test_the_live_watch_tells_within_seconds_and_only_once(filled):  # noqa: F811
    w = World(Desk(filled.paths[1]))
    stops.change(w.desk, "PEPE", 95.0, int(w.now))
    w.restart()
    assert "PEPE" in w.w.wanted()
    w.tick(96)
    w.tick(94.9)
    w.tick(94)
    w.restart()
    w.tick(93)
    (_, title, body, _, route), = w.out.alerts
    assert title == "PEPE has reached your stop" and "Price €75.92 ($94.9), your stop €76 ($95)." in body and route == "stops"
    assert stops.check(w.desk, w.source, int(w.now) + 60, lambda: False) == []


def test_the_screens_reach_them_and_a_backup_keeps_them(world, filled):  # noqa: F811
    assert filled("stop_set", coin="SOL", price=90.0) == {"waits_until": None}
    assert filled("stops")["rows"][0]["stop"]["price"] == 90 and filled("own_account")["bare"] == ["PEPE"]
    saved = filled("backup")
    world[1].put("stops", {})
    filled("restore", data=saved)
    assert filled("stops")["rows"][0]["stop"]["price"] == 90
    broken = dict(saved, stops={"SOL": {"price": "x"}})
    assert filled("restore", data=broken)["error"] == "NOT_A_BACKUP"
    old = {k: v for k, v in saved.items() if k != "stops"}
    assert "error" not in filled("restore", data=old) and filled("stops")["rows"][0]["stop"]["price"] == 90       # made before there were stops
