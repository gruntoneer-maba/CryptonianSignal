"""The live watch, with a made-up stream and a made-up clock."""
import datetime as dt
from contextlib import contextmanager

import pytest

from cryptonian import desk as d
from cryptonian import fast, spot
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic, seconds
from cryptonian.desk import Desk
from cryptonian.fast import Watcher, follow
from cryptonian.watch import Phone, mail_out
from tests.fakes import FakeCoinbase, spot_product
from tests.test_app import NOW, filled, phone  # noqa: F401

START = float(NOW // 60 * 60)
WORDS = Phone("en", "Europe/Dublin")
DEEP = {"bids": [(99.95, 1_000)], "asks": [(100.05, 1_000)]}


class Out:
    def __init__(self):
        self.alerts, self.held, self.mobile, self.connected, self.left = [], None, False, True, 10 ** 9

    def go(self):
        self.left -= 1
        return self.left >= 0
    online = lambda self: self.connected
    metered = lambda self: self.mobile
    asleep = lambda self: 2

    def hold(self, on):
        self.held = on

    def alert(self, key, title, body, quiet, route):
        self.alerts.append((key, title, body, quiet, route))


class World:
    """One coin, PEPE, that usually trades $5,000,000 a day, so $17,361 in five minutes."""

    def __init__(self, desk):
        self.desk, self.now, self.out = desk, START, Out()
        self.fake = FakeCoinbase(now=NOW)
        self.fake.spot, self.fake.books["PEPE-USD"] = [spot_product("PEPE")], DEEP
        self.source = CoinbasePublic(self.fake, clock=lambda: self.now, sleep=lambda s: None, attempts=1)
        spot.update_list(desk, self.source, NOW)
        desk.change("spikes", True, NOW)
        self.restart()

    def restart(self):
        self.w = Watcher(self.desk, self.source, WORDS, self.out, clock=lambda: self.now)
        return self.w

    def message(self, price, volume=50_000.0, coin="PEPE", late=0.05):
        t = dt.datetime.fromtimestamp(self.now - late, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")
        return {"channel": "ticker_batch", "timestamp": t + "789Z", "events": [{"type": "update", "tickers": [
            {"product_id": coin + "-USD", "price": str(price), "volume_24_h": str(volume)}]}]}

    def tick(self, price, after=5.0, **kw):
        self.now += after
        self.w.take(self.message(price, **kw))
        self.w.tend()

    def traded(self, usd, price=103.0, ago=60):
        """Coinbase's candles say that this much was traded a minute ago."""
        start = int(self.now) // 60 * 60 - ago
        self.fake.bars["PEPE-USD"] = [(start - 600, 100, 100, 100, 100, 1), (start, price, price, price, price, usd / price)]

    def quietly(self, minutes, price=100.0):
        for _ in range(minutes * 12):
            self.tick(price)


@pytest.fixture
def world(filled):  # noqa: F811
    return World(Desk(filled.paths[1]))


def test_a_spike_is_told_once_with_its_costs_and_no_advice(world):
    world.quietly(6)
    world.traded(200_000)
    world.tick(104.9)
    assert world.out.alerts == []
    world.tick(105.0)
    (key, title, body, quiet, route), = world.out.alerts
    assert title == "PEPE is up 5.0% in 5 minutes" and "$200K traded" in body and "12 times the usual" in body and "must rise another 1.1%" in body and not quiet
    assert "not a buy signal" in body and "LONG" not in body and "limits" not in body
    s = world.desk.spikes()[0]
    assert route == "spot/PEPE?spike=%d" % s["id"] and s["before"] == 100 and s["rise"] == pytest.approx(0.05) and s["usd"] == pytest.approx(200_000)
    for price in (106, 110, 125):
        world.tick(price)
    world.restart()
    world.tick(140)
    assert len(world.out.alerts) == 1                      # six hours of silence about this coin, even after a restart


def test_it_is_told_again_after_six_hours(world):
    world.quietly(6)
    world.traded(200_000)
    world.tick(105)
    world.now += 6 * HOUR
    world.quietly(6, 105)
    world.traded(200_000)
    world.tick(111)
    assert len(world.out.alerts) == 2


def test_a_rise_without_volume_is_no_spike_until_the_volume_comes(world):
    world.quietly(6)
    world.traded(100_000)                                  # only six times the usual
    world.tick(106)
    asked = len(world.fake.calls)
    world.tick(106)
    assert world.out.alerts == [] and len(world.fake.calls) == asked       # not asked again within ten seconds
    world.traded(200_000)
    world.tick(106, after=6)
    assert len(world.out.alerts) == 1


def test_a_slow_rise_is_no_spike(world):
    for i in range(200):
        world.traded(900_000)
        world.tick(100 * 1.0007 ** i)                      # 4.3% in five minutes, 15% in all
    assert world.out.alerts == []


def test_volume_from_before_the_window_does_not_count(world):
    world.quietly(6)
    world.traded(900_000, ago=6 * 60)
    world.tick(106)
    assert world.out.alerts == []


def test_a_young_coin_is_left_out(world):
    world.fake.spot = [spot_product("PEPE", new_at=dt.datetime.fromtimestamp(NOW - 6 * DAY, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))]
    spot.update_list(world.desk, world.source, NOW)
    world.quietly(6)
    world.traded(900_000)
    world.tick(110)
    assert world.out.alerts == [] and world.desk.spikes() == []


def test_the_owner_may_ask_for_larger_spikes_only(world):
    world.desk.change("spike_rise", 0.08, NOW)
    world.quietly(6)
    world.traded(900_000)
    world.tick(107)
    assert world.out.alerts == []
    world.tick(108.5, after=11)
    assert len(world.out.alerts) == 1


def test_after_a_gap_the_price_from_before_is_asked_from_coinbase(world):
    world.quietly(6)
    world.now += 600                                       # ten minutes without a connection
    world.traded(900_000)
    at = int(world.now) // 60 * 60
    world.fake.bars["PEPE-USD"] = [(at - 420, 107, 107, 107, 107, 1), (at - 60, 108, 108, 108, 108, 9_000)]
    world.tick(109)
    assert world.out.alerts == []                          # up 9% since the gap began, but only 2% in five minutes
    assert world.w.stats["gaps"][0][1] == pytest.approx(605)
    world.tick(113, after=11)
    assert len(world.out.alerts) == 1 and world.desk.spikes()[0]["before"] == 107 and world.desk.spikes()[0]["after_gap"]


def test_a_spike_soon_after_the_start_is_checked_with_coinbase(world):
    world.tick(100)
    world.traded(900_000)
    world.tick(105.5)
    assert len(world.out.alerts) == 1


def test_when_coinbase_does_not_answer_nothing_is_claimed(world):
    world.quietly(6)
    world.traded(900_000)
    world.fake.fail = [OSError("down")]
    world.tick(106)
    assert world.out.alerts == [] and world.desk.incidents()[-1]["code"] == "SPIKE_NOT_CHECKED"
    world.fake.fail = []
    world.tick(106, after=11)
    assert len(world.out.alerts) == 1


def test_a_missing_order_book_does_not_hold_the_alert_back(world):
    world.quietly(6)
    world.traded(900_000)
    world.fake.books["PEPE-USD"] = {"bids": [], "asks": []}
    world.tick(106)
    assert len(world.out.alerts) == 1 and "must rise" not in world.out.alerts[0][2]


def test_the_alert_names_the_limits_of_the_owner(world):
    world.desk.change("spot_budget_usd", 2_000, NOW)
    world.quietly(6)
    world.traded(900_000)
    world.tick(106)
    assert "at most $82" in world.out.alerts[0][2]


def test_during_a_loss_limit_it_says_so(world):
    world.desk.change("spot_budget_usd", 2_000, NOW)
    world.desk.put("halt", {"paper": None, "real": "DAILY_LOSS_LIMIT"})
    world.quietly(6)
    world.traded(900_000)
    world.tick(106)
    assert "no new trades" in world.out.alerts[0][2] and "at most" not in world.out.alerts[0][2]


def test_a_spike_is_never_emailed_because_the_email_would_come_too_late(world):
    world.quietly(6)
    world.traded(900_000)
    world.tick(106)
    sent = []
    mail_out(world.desk, "re_12345678901", "a@b.ie", WORDS, int(world.now), lambda *a: sent.append(a))
    assert sent == [] and world.desk.recent_alerts()[0]["title"].startswith("PEPE")


# Coins the owner bought ------------------------------------------------------------------------------
def bought(world, price=100.0, rule="target8", money="real"):
    id = d.buy_spot(world.desk, "PEPE", price, 30.0, money, rule, None, int(world.now), 1.25, None, None, None)
    world.w.reload()
    return id


@pytest.mark.parametrize("rule, prices, title", [
    ("target8", [103, 107.9, 108.1, 109], "PEPE has reached your target"), ("target8", [103, 94.9, 94], "PEPE has fallen to your stop"),
    ("trail4", [103, 110, 106, 105.5, 105], "PEPE has turned back from its high"), ("target8", [103] * 30, None)])
def test_the_way_out_is_told_once(world, rule, prices, title):
    world.quietly(1)
    bought(world, rule=rule)
    for p in prices:
        world.tick(p)
    assert [a[1] for a in world.out.alerts if a[0].startswith("spot:")] == ([title] if title else [])


def test_the_hour_ends_even_when_no_price_comes(world):
    world.quietly(1)
    bought(world)
    world.tick(101)
    world.now += HOUR
    world.w.tend()
    (key, title, body, quiet, route), = world.out.alerts
    assert title == "Your hour in PEPE is over" and "about -0.0% after costs" in body
    assert route == "journal" and "can't sell for you" in body


def test_a_moved_stop_counts(world):
    world.quietly(1)
    id = bought(world)
    d.move_stop(world.desk, id, 99.0)
    world.w.reload()
    world.tick(98.9)
    assert [a[1] for a in world.out.alerts] == ["PEPE has fallen to your stop"]


def test_the_high_survives_a_restart_and_a_gap(world):
    world.quietly(1)
    bought(world, rule="trail8")
    world.tick(110)
    world.restart()
    world.tick(102)
    assert world.out.alerts == []                          # 7.3% below 110
    world.now += 600
    at = int(world.now) // 60 * 60
    world.fake.bars["PEPE-USD"] = [(at - 120, 112, 112, 112, 112, 5)]          # the high came while nobody listened
    world.restart()
    world.tick(103)
    assert [a[1] for a in world.out.alerts] == ["PEPE has turned back from its high"]


def test_a_coin_that_was_bought_is_watched_even_when_it_leaves_the_list(world):
    bought(world)
    world.fake.spot = [spot_product("WIF")]
    spot.update_list(world.desk, world.source, NOW)
    world.w.reload()
    assert world.w.wanted() == ["PEPE", "WIF"]


# When it watches ---------------------------------------------------------------------------------------
def test_quiet_hours_rest_unless_a_trade_is_open(world):
    world.desk.change("quiet", {"on": True, "from": "00:00", "to": "23:59"}, NOW)
    world.w.reload()
    assert world.w.wanted() == []
    bought(world)
    assert world.w.wanted() == ["PEPE"]
    world.tick(94)
    world.traded(900_000)
    world.tick(107)
    assert [a[3] for a in world.out.alerts] == [False, True]                  # the exit is loud, the spike is not


def test_only_on_wifi_if_the_owner_wants_that(world):
    world.out.mobile = True
    assert world.w.wanted() == ["PEPE"]
    world.desk.change("spike_wifi", True, NOW)
    world.w.reload()
    assert world.w.wanted() == []


def test_a_coin_the_account_may_not_trade_is_not_watched(world):
    world.desk.put("account", {"spot": {"ts": NOW, "fee": 0.004, "products": {"WIF": ["USDC"]}}})
    world.w.reload()
    assert world.w.wanted() == []


# The connection ----------------------------------------------------------------------------------------
def run(world, script):
    """`script` holds what each connection gives: messages, or an error to raise."""
    opened, slept = [], []

    @contextmanager
    def connect(coins):
        opened.append(coins)
        world.desk.log(0, "", "", "")
        if not script:
            world.out.left = 0
            yield iter(())
            return
        yield (say(world, x) for x in script.pop(0))

    def say(world, x):
        world.now += 5
        if isinstance(x, Exception):
            raise x
        return x and world.message(x)

    def sleep(s):
        world.now += s
        slept.append(s)
    follow(world.w, connect, sleep)
    return opened, slept


def test_a_lost_connection_is_opened_again(world):
    opened, slept = run(world, [[100, 100, OSError("lost")], [OSError("no")], [OSError("no")], [100, None, 100, OSError("lost")]])
    assert len(opened) == 5 and slept == [2, 4, 8, 2] and world.out.held is True
    fast_ = world.desk.get("fast")
    assert len(fast_["gaps"]) == 1 and fast_["gaps"][0][1] == pytest.approx(34, abs=1)


def test_nonsense_from_the_stream_does_not_end_the_watch(world):
    @contextmanager
    def connect(coins):
        world.out.left = 0
        yield iter([{"channel": "ticker_batch"}])
    follow(world.w, connect, lambda s: None)
    with pytest.raises(OSError):
        world.w.take({"type": "error", "message": "too many"})
    world.w.take({"channel": "subscriptions", "events": []})


def test_without_a_network_the_processor_may_sleep(world):
    world.out.connected, world.out.left = False, 3
    opened, slept = run(world, [])
    assert opened == [] and slept == [5, 5, 5] and world.out.held is False


def test_switching_it_off_ends_the_watch_and_forgets_its_figures(world):
    world.quietly(1)
    world.w.save()
    world.desk.change("spikes", False, NOW)
    run(world, [])
    assert world.desk.get("fast") is None


def test_the_screen_shows_how_well_it_works(world, filled):  # noqa: F811
    world.quietly(6)
    world.now += 600
    world.quietly(4)
    world.w.save()
    filled.clock = world.now
    s = filled("spikes")
    assert s["on"] and s["fast"]["longest"] == pytest.approx(605) and s["fast"]["share"] == pytest.approx(1 - 605 / 1200, abs=0.01)
    filled.clock = world.now + 300
    assert filled("spikes")["fast"]["share"] == pytest.approx(1 - 905 / 1500, abs=0.01)     # away since the last message


def test_a_wrong_clock_on_the_phone_does_not_look_like_a_lost_connection(world, filled):  # noqa: F811
    world.quietly(6)
    message = world.message(100)
    world.now += 500                                           # the owner's phone is minutes ahead of Coinbase
    world.w.take(message)
    world.w.save()
    filled.clock = world.now + 10
    s = filled("spikes")
    assert s["now"] - s["fast"]["last"] == pytest.approx(10, abs=1) and s["fast"]["longest"] < 60


def test_a_pause_is_not_a_gap(world):
    world.quietly(1)
    world.w.pause()
    world.now += 8 * HOUR
    world.quietly(1)
    assert world.w.stats["gaps"] == [] and world.w.unbroken > world.now - 61


# Practice --------------------------------------------------------------------------------------------
def test_a_practice_alert_measures_its_own_delay(world, filled, monkeypatch):  # noqa: F811
    monkeypatch.setattr("cryptonian.app.time.time", lambda: world.now)
    assert filled("practise") == {}
    world.quietly(1)
    assert [a[0] for a in world.out.alerts] == [] or world.desk.get("fast.practice").get("delay") is not None
    world.now += 40                                        # the phone slept through the planned moment
    world.tick(100)
    p = filled("spikes")["practice"]
    assert [a[0] for a in world.out.alerts] == ["practice"] and p["asleep"] == 2 and p["delay"] >= 0
    world.quietly(2)
    assert len(world.out.alerts) == 1


def test_a_practice_waits_for_a_price_that_was_sent_after_the_planned_moment(world):
    world.quietly(1)
    world.desk.put("fast.practice", {"at": world.now + 7})
    world.w.reload()
    world.tick(100, after=8, late=3.0)                     # it arrives after that moment, but it left before
    assert world.out.alerts == []
    world.tick(100, after=2, late=0.05)
    assert world.w.practice["delay"] == pytest.approx(3.0, abs=0.01)


def test_a_practice_survives_a_change_of_the_phones_clock(world):
    world.quietly(1)
    offset = 500                                           # the phone's clock is set forward, Coinbase's is not
    world.w.clock = lambda: world.now + offset
    world.desk.put("fast.practice", {"at": world.now + offset + 60})
    world.w.reload()
    world.quietly(35)
    assert world.w.practice["delay"] < 5 * 300 and len(world.out.alerts) == 1


def test_no_practice_while_it_is_off(filled):  # noqa: F811
    assert filled("practise") == {"error": "SPIKES_ARE_OFF"}


def test_coinbase_times_may_have_nine_digits():
    assert seconds("2026-12-26T21:32:46.767174932Z") == pytest.approx(1798320766.767, abs=0.001) and seconds("2026-12-26T21:32:46Z") == 1798320766
    assert fast.short_usd(1_234_567) == "$1.2M" and fast.short_usd(999_700) == "$1.0M" and fast.short_usd(52_400) == "$52K"


# Why there was no alert ----------------------------------------------------------------------------
def reasons(world, filled, *products):
    world.fake.spot = [spot_product("PEPE", price_percentage_change_24h="9"), *products]
    spot.update_list(world.desk, world.source, int(world.now))
    filled.clock = world.now
    return {r["coin"]: r for r in filled("spikes")["risen"]}


def test_the_screen_says_why_a_large_rise_caused_no_alert(world, filled):  # noqa: F811
    world.quietly(6)
    world.traded(60_000)
    world.tick(106)
    world.traded(100_000)                                      # closer, but still less than ten times the usual
    world.tick(107, after=11)
    world.traded(30_000)
    world.tick(107, after=11)
    assert world.out.alerts == []
    found = reasons(world, filled, spot_product("TINY", usd="61000", price_percentage_change_24h="27"), spot_product("CALM", price_percentage_change_24h="4"),
                    spot_product("USDT", price_percentage_change_24h="30"))
    assert list(found) == ["TINY", "PEPE"] and found["TINY"]["why"] == "THIN"
    assert found["PEPE"]["why"] == "FEW" and found["PEPE"]["usd"] == pytest.approx(100_000) and found["PEPE"]["need"] == pytest.approx(170_000, rel=0.1)
    world.traded(200_000)
    world.tick(107, after=11)
    assert len(world.out.alerts) == 1 and reasons(world, filled)["PEPE"]["why"] == "TOLD"


def test_a_slow_rise_is_only_called_slow_if_the_watch_saw_all_of_it(world, filled):  # noqa: F811
    world.quietly(6)
    world.w.save()
    assert reasons(world, filled)["PEPE"]["why"] == "AWAY"         # on for six minutes only
    seen = world.desk.get("fast")
    world.desk.put("fast", dict(seen, since=world.now - 2 * DAY, gaps=[]))
    assert reasons(world, filled)["PEPE"]["why"] == "SLOW"
    assert reasons(world, filled, spot_product("LATE", price_percentage_change_24h="50"))["LATE"]["why"] == "JOINED"      # it was too quiet until this reading
    assert reasons(world, filled, spot_product("LATE", price_percentage_change_24h="50"))["LATE"]["ts"] == int(world.now)
    world.desk.put("fast", dict(seen, since=world.now - 2 * DAY, gaps=[[world.now - 5 * HOUR, HOUR]]))
    assert reasons(world, filled)["PEPE"]["why"] == "AWAY"
    world.desk.put("fast", None)
    assert reasons(world, filled)["PEPE"]["why"] == "AWAY"


def test_a_list_from_an_older_version_still_shows(world, filled):  # noqa: F811
    known = world.desk.get("spot.list")
    world.desk.put("spot.list", {"ts": known["ts"], "coins": [{k: v for k, v in c.items() if k != "joined"} for c in known["coins"]]})
    assert filled("spikes")["risen"] == []
    assert world.fake.spot and spot.update_list(world.desk, world.source, NOW) and world.desk.get("spot.list")["coins"][0]["joined"] == 0


def test_an_alert_for_a_coin_that_coinbase_will_stop_trading_says_so_first(world):
    world.desk.change("spot_budget_usd", 2000, NOW)
    world.desk.put("spot.ends", {"ts": NOW, "coins": {"PEPE": {"at": NOW + 9 * DAY, "link": None}}})
    world.quietly(6)
    world.traded(200_000)
    world.tick(106)
    body = world.out.alerts[0][2]
    assert body.startswith("Warning: Coinbase says it stops trading this coin on " + WORDS.time(NOW + 9 * DAY)) and "Your limits allow at most" not in body
