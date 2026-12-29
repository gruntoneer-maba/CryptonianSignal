"""Unusual volume: the list of all coins, the live alerts and their scorecard."""
import pytest

from cryptonian import bursts, score, spot
from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.coinbase import CoinbasePublic
from cryptonian.desk import Desk, Refused, follows_live
from tests.fakes import FakeCoinbase, spot_product, suspension
from tests.test_app import NOW, filled, phone  # noqa: F401
from tests.test_fast import World
from tests.test_score import T

MIN = 60
USUAL = 5_000_000 / 288                                    # what PEPE trades in five minutes


@pytest.fixture
def world(filled):  # noqa: F811
    w = World(Desk(filled.paths[1]))
    w.desk.change("spikes", False, NOW)
    w.desk.change("volume_alerts", True, NOW)
    w.restart()
    return w


def burst(world, usd, price=100.0, before=100.0, stream=True, after=5.0):
    """The stream reports the trades, and Coinbase's candles say when they happened."""
    now = int(world.now + after)
    minute = now // MIN * MIN
    world.fake.bars["PEPE-USD"] = [(minute - 30 * MIN, before, before, before, before, 1), (minute - MIN, min(price, before), max(price, before), before, price, usd / ((price + before) / 2))]
    world.volume = 50_000.0 + (usd / ((price + before) / 2) if stream else 0)
    world.tick(price, after=after, volume=world.volume)


def calm(world, minutes, price=100.0):
    """Nothing is traded, so the volume of 24 hours stays where it is."""
    for _ in range(minutes * 12):
        world.tick(price, volume=getattr(world, "volume", 50_000.0))


# The measure and the list ------------------------------------------------------------------------------
def test_five_minutes_are_measured_against_the_coins_own_day():
    bars = [Bar(0, 9, 9, 9, 10.0, 5), Bar(600, 10, 12, 10, 11, 100), Bar(840, 11, 11, 11, 11, 10), Bar(900, 50, 50, 50, 50, 1e6)]
    x = bursts.measure(bars, 600, 900, 288 * 121.0)
    assert x["usd"] == pytest.approx(100 * 11 + 10 * 11) and x["times"] == pytest.approx(10) and (x["before"], x["price"]) == (10.0, 11) and x["change"] == pytest.approx(0.1)
    quiet = bursts.measure(bars[:1], 600, 900, 1e6)
    assert (quiet["usd"], quiet["times"], quiet["change"]) == (0, 0, 0)
    assert bursts.measure([], 600, 900, 1e6)["change"] is None and bursts.measure(bars[1:2], 600, 900, 1e6)["before"] == 10


def three(filled):  # noqa: F811
    desk, fake = Desk(filled.paths[1]), FakeCoinbase(now=NOW)
    fake.spot = [spot_product("BIG", usd="500000000"), spot_product("PEPE"), spot_product("THIN", usd="300000")]
    source = CoinbasePublic(fake, clock=lambda: NOW, sleep=lambda s: None, attempts=1)
    spot.update_list(desk, source, NOW)
    end = (NOW - bursts.SETTLED) // MIN * MIN
    fake.bars = {"BIG-USD": [(end - MIN, 100, 100, 100, 100, 30_000)], "PEPE-USD": [(end - 6 * MIN, 100, 100, 100, 100, 1), (end - MIN, 94, 100, 100, 94, 4_000), (end, 1, 1, 1, 1, 1e9)], "THIN-USD": [(end - MIN, 100, 100, 100, 100, 200)]}
    fake.calls.clear()
    return desk, fake, source, end


def test_the_list_is_sorted_by_times_usual_with_small_amounts_apart(filled):  # noqa: F811
    desk, fake, source, end = three(filled)
    desk.put("spot.ends", {"ts": NOW, "coins": {"PEPE": {"at": NOW + DAY, "link": None}}})
    assert bursts.scan(desk, source, NOW, lambda: False) and len(fake.calls) == 3
    v = filled("bursts")
    assert [r["coin"] for r in v["rows"]] == ["PEPE", "THIN", "BIG"]       # THIN is 19 times its usual, but that is one order of $20,000
    pepe, thin, big = v["rows"]
    assert (pepe["unusual"], thin["unusual"], big["unusual"], v["unusual"], v["ts"], v["missed"]) == (True, False, False, 1, end, 0)
    assert pepe["times"] == pytest.approx(4_000 * 97 / USUAL) and pepe["change"] == pytest.approx(-0.06) and pepe["ends"]["at"] == NOW + DAY and thin["times"] > 10


def test_what_could_not_be_read_is_counted_and_nothing_replaces_a_good_list(filled):  # noqa: F811
    desk, fake, source, end = three(filled)
    fake.fail = [OSError("away")]
    assert bursts.scan(desk, source, NOW, lambda: False) and filled("bursts")["missed"] == 1
    fake.fail = [OSError("away")] * 3
    assert not bursts.scan(desk, source, NOW + 600, lambda: False) and filled("bursts")["ts"] == end
    assert not bursts.scan(desk, source, NOW + 600, lambda: True)


def test_it_never_asks_faster_than_coinbase_allows(filled):  # noqa: F811
    desk, fake, source, end = three(filled)
    now, asked = [0.0], []
    fake_minutes = source.minutes
    source.minutes = lambda *a: (asked.append(now[0]), now.__setitem__(0, now[0] + 0.01), fake_minutes(*a))[2]
    bursts.scan(desk, source, NOW, lambda: False, lambda: now[0], lambda s: now.__setitem__(0, now[0] + s))
    assert asked == pytest.approx([0, bursts.PACE, 2 * bursts.PACE])


def test_the_app_reads_with_coinbases_clock_and_not_twice_in_a_row(filled, monkeypatch):  # noqa: F811
    desk, fake, source, end = three(filled)
    monkeypatch.setattr(bursts, "Connection", lambda timeout: type("C", (), {"__call__": lambda self, url: ({"epochMillis": str(NOW * 1000)}, NOW) if url.endswith("/time") else fake(url), "close": lambda self: None})())
    assert bursts.refresh(filled.paths[1]) == "" and filled("bursts")["ts"] == end and len(fake.calls) == 3
    assert bursts.refresh(filled.paths[1]) == "" and len(fake.calls) == 3
    desk.put("bursts", None)
    fake.fail = [OSError("away")] * 6
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert bursts.refresh(filled.paths[1]) == "VOLUME_FAILED" and filled("bursts")["rows"] == []


# Live alerts --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("price, words", [(98.0, "fell 2.0%: heavy selling"), (103.0, "rose 3.0%"), (100.1, "hardly moved")])
def test_a_burst_is_told_once_with_the_way_the_price_went(world, price, words):
    calm(world, 1)
    burst(world, 60 * USUAL, price)
    (key, title, body, quiet, route), = world.out.alerts
    assert title == "PEPE: 60 times its usual volume" and words in body and "€833K traded" in body and "not a" in body and "signal" in body and "LONG" not in body and not quiet
    x = world.desk.spikes(table="bursts")[0]
    assert route == "spot/PEPE?volume=%d" % x["id"] and x["change"] == pytest.approx(price / 100 - 1) and x["cost"] is not None
    world.now += 2 * HOUR
    world.restart()
    burst(world, 200 * USUAL)
    assert len(world.out.alerts) == 1                      # six hours of silence, even after a restart
    world.now += 5 * HOUR
    world.volume = 50_000.0                                # yesterday's trades have dropped out
    calm(world, 1)
    burst(world, 200 * USUAL)
    assert len(world.out.alerts) == 2 and world.desk.spikes() == []


def test_the_owner_chooses_from_how_many_times(world):
    calm(world, 1)
    burst(world, 45 * USUAL)
    assert world.out.alerts == [] and world.desk.spikes(table="bursts") == []
    calm(world, 6)
    world.volume = 50_000.0
    calm(world, 1)
    world.desk.change("volume_times", 20, NOW)
    calm(world, 1)
    burst(world, 45 * USUAL)
    assert [a[1] for a in world.out.alerts] == ["PEPE: 45 times its usual volume"]
    with pytest.raises(Refused):
        world.desk.change("volume_times", 2, NOW)


def test_old_trades_that_come_late_or_drop_out_are_no_burst(world):
    calm(world, 1)
    burst(world, 1, stream=False)
    for v in (40_000.0, 60_000.0):                         # after a gap the stream jumps, but the candles know better
        world.tick(100, volume=v)
    assert world.out.alerts == []


def test_a_burst_grows_until_it_is_large_enough(world):
    calm(world, 1)
    for i in range(1, 13):
        burst(world, i * 10 * USUAL)
        if world.out.alerts:
            break
    assert [a[1] for a in world.out.alerts] == ["PEPE: %d0 times its usual volume" % i] and i in (5, 6)


def test_with_spike_alerts_only_it_is_kept_but_not_told(world):
    world.desk.change("volume_alerts", False, NOW)
    assert world.restart().wanted() is None
    world.desk.change("spikes", True, NOW)
    world.restart()
    calm(world, 1)
    burst(world, 60 * USUAL)
    assert world.out.alerts == [] and len(world.desk.spikes(table="bursts")) == 1


def test_a_spike_and_its_volume_are_one_piece_of_news(world):
    world.desk.change("spikes", True, NOW)
    world.restart()
    calm(world, 6)
    burst(world, 60 * USUAL, 106.0)
    assert [a[0].split(":")[0] for a in world.out.alerts] == ["spike"] and len(world.desk.spikes(table="bursts")) == 1


def test_a_rise_is_no_spike_alert_when_only_volume_alerts_are_on(world):
    calm(world, 6)
    burst(world, 60 * USUAL, 106.0)
    assert [a[0].split(":")[0] for a in world.out.alerts] == ["volume"] and world.desk.spikes() == []


def test_a_coin_that_coinbase_will_drop_says_so_first(world):
    spot_ends = spot.endings([suspension("PEPE-USD")])
    world.desk.put("spot.ends", {"ts": NOW, "coins": spot_ends})
    calm(world, 1)
    burst(world, 60 * USUAL)
    assert world.out.alerts[0][2].startswith("Warning: Coinbase says it stops trading this coin")


# Screens ----------------------------------------------------------------------------------------------------
def test_the_screens_know_it(filled):  # noqa: F811
    desk = Desk(filled.paths[1])
    v = filled("bursts")
    assert (v["on"], v["live"], v["rows"], v["ts"], v["times"]) == (False, False, [], None, [20, 50, 100]) and not follows_live(desk.settings(NOW))
    filled("change", key="volume_alerts", value=True)
    id = desk.save_spike("PEPE", NOW - 60, {"price": 1.0, "before": 1.0, "change": 0.0, "usd": 1e6, "day_usd": 5e6, "times": 57.0, "cost": 0.002, "at": NOW - 60}, "bursts")
    v = filled("bursts")
    assert v["on"] and v["live"] and [x["id"] for x in v["seen"]] == [id] and filled("stops")["live"] and not filled("spikes")["on"] and filled("spikes")["rows"] == []
    p = filled("spot_plan", coin="PEPE", volume=id)
    assert p["burst"]["times"] == 57 and p["spike"] is None
    filled("forget")
    assert filled("bursts")["seen"] == []


def test_the_scorecard_keeps_bursts_apart_and_splits_them_by_direction(phone):  # noqa: F811
    fake = FakeCoinbase(now=T)
    phone("settings")
    desk, source = Desk(phone.paths[1]), CoinbasePublic(fake, clock=lambda: T, sleep=lambda s: None, attempts=1)
    for i, (coin, change) in enumerate((("WIF", 0.02), ("AERO", -0.03), ("ETH", 0.01))):
        desk.save_spike(coin, T + 7 + i, {"price": 1.0, "before": 1.0, "change": change, "usd": 1e6, "day_usd": 5e6, "times": 60, "cost": 0.0, "at": T}, "bursts")
        fake.bars[coin + "-USD"] = [(T + 180, 1.0, 1.0, 1.0, 1.0, 1), (T + 1800, 1.0, 1.0, 1.0, (1.2, 0.8, 9.0)[i], 1)]
    score.update(desk, source, T + HOUR + 600, lambda: False)
    v = score.view(desk, T + HOUR + 600, "bursts")
    up, down = v["rising"]["hour"], v["falling"]["hour"]
    assert (up["n"], down["n"], v["hour"]["n"], v["futures"]) == (1, 1, 2, 1) and up["mean"] > 0.1 and down["mean"] < -0.1 and not any("ETH" in c for c in fake.calls)
    assert score.view(desk, T + HOUR + 600)["rows"] == [] and phone("scorecard", of="bursts")["rows"][0]["times"] == 60


def test_only_two_tables_hold_what_was_seen(phone):  # noqa: F811
    phone("settings")
    with pytest.raises(ValueError):
        Desk(phone.paths[1]).spikes(table="kv")
