"""The urge button: one tap, and later what the purchase would have brought."""
import json

import pytest

from cryptonian import score, spot, urges
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic
from cryptonian.desk import Desk
from cryptonian.spikes import after_costs
from tests.fakes import FakeCoinbase, spot_product
from tests.test_app import phone  # noqa: F401
from tests.test_score import T

WEEK = 7 * DAY


@pytest.fixture
def world(phone):  # noqa: F811
    fake = FakeCoinbase(now=T)
    phone("settings")
    desk, source = Desk(phone.paths[1]), CoinbasePublic(fake, clock=lambda: T, sleep=lambda s: None, attempts=1)
    fake.spot = [spot_product("WIF"), spot_product("AERO"), spot_product("ETH"), spot_product("QUIET", usd="50000")]
    spot.update_list(desk, source, T)
    desk.put("spot.costs", {c: {"ts": T, "share": 0.002} for c in ("WIF", "AERO", "ETH")})
    fake.calls.clear()
    return fake, desk, source


def prices(fake, coin, tap, hour, day=None, week=None):
    buy = urges.bought_at(tap)
    rows = [(buy, 100.0)] + [(buy + span - 60, p) for span, p in ((HOUR, hour), (DAY, day), (WEEK, week)) if p]
    fake.bars[coin + "-USD"] = [(t, p, p, p, p, 1) for t, p in rows]


def look(world, now):
    fake, desk, source = world
    urges.update(desk, source, now, lambda: False)
    return urges.view(desk, now)


def test_one_tap_is_enough_and_works_without_a_connection(world):
    fake, desk, _ = world
    u = urges.add(desk, "WIF", T + 7)
    assert (u["coin"], u["ts"], u["mood"], u["again"], u["why"]) == ("WIF", T + 7, None, False, None) and fake.calls == []
    again = urges.add(desk, "WIF", T + 1800)
    assert again["again"] and again["id"] == u["id"] and len(desk.urges()) == 1
    assert not urges.add(desk, "WIF", T + 7 + HOUR)["again"] and not urges.add(desk, "AERO", T + 8)["again"] and len(desk.urges()) == 3
    for coin in ("NOPE", "wif", None, "A/../B"):
        with pytest.raises(urges.Refused):
            urges.add(desk, coin, T)


def test_the_result_is_what_buying_at_the_tap_would_have_left(world):
    fake, desk, _ = world
    urges.add(desk, "WIF", T + 7)
    prices(fake, "WIF", T + 7, 110.0, 80.0, 130.0)
    assert look(world, T + 300)["rows"][0]["why"] == "WAITS" and fake.calls == []
    r = look(world, T + HOUR + 600)["rows"][0]
    assert r["price"] == 100 and r["hour"] == pytest.approx(after_costs(0.1, 0.002, 0.005)) and r["day"] is None and r["why"] == "WAITS"
    look(world, T + DAY + 600)
    v = look(world, T + WEEK + 600)
    assert v["rows"][0]["why"] is None and v["totals"]["day"]["sum_eur"] == pytest.approx(100 * after_costs(-0.2, 0.002, 0.005)) and v["totals"]["week"]["gained"] == 1
    asked = len(fake.calls)
    look(world, T + WEEK + 1200)
    assert len(fake.calls) == asked == 4                   # each price once


def test_gains_and_losses_are_added_up_alike_with_their_number(world):
    fake, desk, _ = world
    for coin, day in (("WIF", 150.0), ("AERO", 90.0)):
        urges.add(desk, coin, T)
        prices(fake, coin, T, 100.0, day)
    x = look(world, T + DAY + 600)["totals"]["day"]
    up, down = (after_costs(c, 0.002, 0.005) for c in (0.5, -0.1))
    assert (x["n"], x["gained"]) == (2, 1) and x["sum_eur"] == pytest.approx(100 * (up + down)) and (x["best"], x["worst"]) == (pytest.approx(up), pytest.approx(down))


def test_prices_that_a_test_needs_are_not_touched_and_the_futures_come_later(world, monkeypatch):
    fake, desk, _ = world
    assert urges.add(desk, "WIF", score.FROM - 60)["why"] == "BEFORE" and urges.add(desk, "ETH", T)["why"] == "FUTURE"
    prices(fake, "ETH", T, 105.0, 105.0, 105.0)
    v = look(world, T + 60 * DAY)
    assert fake.calls == [] and {r["coin"]: r["why"] for r in v["rows"]} == {"WIF": "BEFORE", "ETH": "FUTURE"} and v["totals"]["day"]["n"] == 0
    monkeypatch.setattr(score, "FUTURES_COUNT", True)      # months later the result can still be found
    v = look(world, T + 60 * DAY)
    assert v["totals"]["week"]["n"] == 1 and v["left"]["BEFORE"] == 1 and v["left"]["FUTURE"] == 0


def test_a_coin_that_was_bought_after_all_does_not_count(world, phone):  # noqa: F811
    fake, desk, _ = world
    prices(fake, "WIF", T, 110.0)
    urges.add(desk, "WIF", T)
    entry = {"kind": "taken", "market": "spot", "coin": "WIF", "opened": T + 2 * HOUR}
    for money, why, n in (("paper", "WAITS", 1), ("real", "BOUGHT", 0)):
        with desk.db:
            desk.db.execute("INSERT INTO journal(entry) VALUES(?)", (json.dumps(dict(entry, money=money)),))
        v = look(world, T + HOUR + 600)
        assert v["rows"][0]["why"] == why and v["totals"]["hour"]["n"] == n and v["rows"][0]["hour"] is not None


def test_a_quiet_coin_gets_its_cost_later_or_is_left_out(world):
    fake, desk, _ = world
    fake.books["QUIET-USD"] = {"bids": [(99.0, 100)], "asks": [(101.0, 100)]}
    urges.add(desk, "QUIET", T)
    prices(fake, "QUIET", T, 100.0)
    v = look(world, T + HOUR + 600)
    assert v["rows"][0]["hour"] < -0.02
    fake.books["QUIET-USD"] = {"bids": [(99.0, 0.01)], "asks": [(101.0, 0.01)]}
    urges.add(desk, "QUIET", T + 2 * HOUR)
    assert look(world, T + 4 * HOUR)["rows"][0]["why"] == "THIN"


def test_no_trades_later_is_said_and_a_lost_connection_is_tried_again(world):
    fake, desk, _ = world
    urges.add(desk, "WIF", T)
    fake.fail = [OSError("away")]
    assert look(world, T + HOUR + 600)["rows"][0]["why"] == "WAITS"
    v = look(world, T + HOUR + 1200)
    assert v["rows"][0]["why"] == "NO_PRICE" and v["left"]["NO_PRICE"] == 1 and v["totals"]["hour"]["n"] == 0


def test_the_screens_feel_undo_backup_and_delete(world, phone, monkeypatch):  # noqa: F811
    _, desk, _ = world
    a, b = phone("urge", coin="WIF"), phone("urge", coin="AERO")
    assert phone("urge_feel", id=a["id"], mood="fomo")["mood"] == "fomo" and phone("urge_feel", id=a["id"], mood="greedy") == {"error": "BAD_ENTRY"}
    assert phone("urge_feel", id=999, mood=None) == {"error": "NO_SUCH_ENTRY"}
    phone("urge_delete", id=b["id"])
    assert [(r["coin"], r["mood"]) for r in phone("urges")["rows"]] == [("WIF", "fomo")]
    saved = phone("backup")
    phone("urge", coin="ETH")
    old = {k: v for k, v in saved.items() if k != "urges"}
    phone("restore", data=old)
    assert phone("urges")["n"] == 2                        # a backup from before there were urges leaves them alone
    phone("restore", data=saved)
    assert [r["coin"] for r in phone("urges")["rows"]] == ["WIF"]
    for bad in ({"coin": "../x"}, {"ts": "now"}, {"mood": "x"}, {"cost": -1}, {"buy": "1"}):
        assert phone("restore", data=dict(saved, urges=[dict(saved["urges"][0], **bad)])) == {"error": "NOT_A_BACKUP"}
    assert phone("urges")["n"] == 1
    phone("forget")
    assert phone("urges")["n"] == 0
