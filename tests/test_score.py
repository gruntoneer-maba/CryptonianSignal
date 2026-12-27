import pytest

from cryptonian import score, spot
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic
from cryptonian.desk import Desk
from cryptonian.spikes import after_costs
from tests.fakes import FakeCoinbase
from tests.test_app import phone  # noqa: F401

T = score.FROM + 5 * DAY


@pytest.fixture
def world(phone):  # noqa: F811
    fake = FakeCoinbase(now=T)
    phone("settings")                              # makes the databases
    return fake, Desk(phone.paths[1]), CoinbasePublic(fake, clock=lambda: fake.now, sleep=lambda s: None, attempts=1), phone


def alert(desk, coin="WIF", ts=T + 7, cost=0.002, rise=0.06):
    return desk.save_spike(coin, ts, {"price": 1.0, "before": 0.94, "rise": rise, "usd": 1e5, "day_usd": 1e6, "times": 20, "cost": cost, "at": ts, "after_gap": False})


def look(world, now):
    score.update(world[1], world[2], now, lambda: False)
    return score.view(world[1], now)


def trades(fake, *rows, coin="WIF"):
    fake.bars[coin + "-USD"] = [(t, p, p, p, p, 1) for t, p in rows]


def test_the_purchase_is_two_minutes_late_and_both_sides_are_paid(world):
    fake, desk, _, _ = world
    alert(desk)
    trades(fake, (T, 1.0), (T + 60, 1.05), (T + 120, 1.09), (T + 180, 1.10), (T + 180 + HOUR - 60, 1.21), (T + 180 + HOUR, 9.0), (T + 180 + DAY - 600, 0.88), (T + 180 + DAY, 9.0))
    assert look(world, T + 300)["rows"][0]["why"] == "WAITS" and fake.calls == []
    v = look(world, T + HOUR + 600)
    assert v["rows"][0]["hour"] == pytest.approx(after_costs(0.10, 0.002, 0.005)) and v["rows"][0]["day"] is None and v["hour"]["n"] == 1 and v["day"]["n"] == 0
    v = look(world, T + DAY + 600)
    assert v["rows"][0]["day"] == pytest.approx(after_costs(-0.20, 0.002, 0.005)) and v["rows"][0]["why"] is None
    asked = len(fake.calls)
    look(world, T + DAY + 1200)
    assert asked == len(fake.calls) == 3           # each price once


def test_alerts_that_the_tests_still_need_are_never_looked_up(world):
    fake, desk, _, _ = world
    alert(desk, ts=score.FROM - 1)
    alert(desk, coin="ETH")
    for coin in ("WIF", "ETH"):
        trades(fake, (score.FROM + 180, 1.0), (T + 180, 1.0), coin=coin)
    for now in (score.FROM + HOUR + 600, score.FROM + DAY + 600, T + HOUR + 600, T + DAY + 600):
        v = look(world, now)
    assert fake.calls == [] and {r["coin"]: r["why"] for r in v["rows"]} == {"WIF": "BEFORE", "ETH": "FUTURE"}
    assert (v["before"], v["futures"], v["hour"]["n"], v["hour"]["mean"]) == (1, 1, 0, None)


def test_totals_name_their_number_and_the_middle(world):
    fake, desk, _, _ = world
    for i, coin in enumerate(("WIF", "BONK2", "AERO")):
        alert(desk, coin=coin, ts=T + 7 + i)
        trades(fake, (T + 180, 1.0), (T + 1800, (2.0, 0.9, 0.8)[i]), (T + DAY, 1.0), coin=coin)
    h = look(world, T + DAY + 600)["hour"]
    r = [after_costs(c, 0.002, 0.005) for c in (1.0, -0.1, -0.2)]
    assert (h["n"], h["gained"]) == (3, 1) and h["mean"] == pytest.approx(sum(r) / 3) and h["middle"] == pytest.approx(r[1]) and h["worst"] == pytest.approx(r[2])


def test_a_coin_without_trades_is_counted_as_missing_not_left_out_silently(world):
    fake, desk, _, _ = world
    alert(desk)
    trades(fake)
    v = look(world, T + HOUR + 600)
    assert v["rows"][0]["why"] == "NO_PRICE" and v["no_price"] == 1 and v["hour"]["n"] == 0


def test_a_lost_connection_is_tried_again_and_given_up_after_days(world):
    fake, desk, _, _ = world
    alert(desk, cost=None)
    trades(fake, (T + 180, 1.0), (T + 200 + HOUR - 120, 1.1), (T + DAY, 1.2))
    fake.fail = [OSError("down")]
    assert look(world, T + HOUR + 600)["rows"][0]["hour"] is None
    look(world, T + DAY + 1200)
    assert desk.spikes()[0]["score"] == {"buy": 1.0, "hour": 1.1, "day": 1.2} and score.view(desk, T + 2 * DAY)["rows"][0]["why"] == "NO_PRICE"      # its cost is unknown
    desk.put("spot.costs", {"WIF": {"ts": T, "share": 0.001}})
    assert score.view(desk, T + 2 * DAY)["rows"][0]["why"] is None
    alert(desk, coin="LOST")
    fake.fail = [OSError("down")] * 99
    v = look(world, T + 6 * DAY)
    assert {r["coin"]: r["why"] for r in v["rows"]} == {"WIF": None, "LOST": "NO_PRICE"}


def test_the_screen_gets_it_and_spikes_stay_as_they_were(world):
    _, desk, _, ask = world
    alert(desk, ts=score.FROM - 10)
    ask.clock = T
    assert ask("scorecard")["before"] == 1 and spot.fee(desk)["share"] == ask("scorecard")["fee"]["share"]


def test_the_weekly_backup_holds_what_the_button_would_save(world):
    import hashlib
    import json
    ask = world[3]
    ask("change", key="language", value="ro")
    inner = json.loads(ask("backup_file", version="0.2.70")["text"])
    assert json.loads(inner["text"]) == ask("backup") and inner["manifest"]["sha256"] == hashlib.sha256(inner["text"].encode()).hexdigest()
    assert inner["manifest"]["app"] == "ie.cybercorvus.cryptoniansignal" and inner["manifest"]["created"].endswith("Z")
