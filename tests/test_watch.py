import json
import urllib.error

import pytest

from cryptonian import desk as d
from cryptonian import watch
from cryptonian.approved import Approved
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic
from cryptonian.contracts import CONTRACTS
from cryptonian.desk import Desk
from cryptonian.scene import real
from cryptonian.store import Store
from cryptonian.watch import Phone, quiet_now
from tests.fakes import FakeCoinbase, product
from tests.test_app import NOW, App, filled, phone, quote  # noqa: F401

DUBLIN = Phone("en-IE", "Europe/Dublin")


def coinbase(now=NOW):
    fake = FakeCoinbase(now=now)
    for coin, spec in CONTRACTS.items():
        fake.products[spec.product_id] = product(spec.product_id, "100", str(spec.size), str(spec.tick), root=coin)
    fake.products["BTC-USD"], fake.products["BTC-EUR"] = {"price": "110000"}, {"price": "100000"}
    return fake, CoinbasePublic(fake, clock=lambda: fake.now, sleep=lambda s: None, attempts=2)


@pytest.fixture
def stores(tmp_path):
    return Store(str(tmp_path / "m.sqlite")), Desk(str(tmp_path / "s.sqlite"))


def candle_calls(fake):
    return [u for u in fake.calls if "/candles" in u]


def test_candles_are_fetched_once_an_hour_and_the_chosen_coins_come_first(stores):
    fake, source = coinbase()
    desk = stores[1]
    assert watch.update_candles(desk, source, NOW, lambda: False, ["ZEC"]) == 24
    assert "ZEC-20DEC30" in candle_calls(fake)[0]
    fake.calls.clear()
    assert watch.update_candles(desk, source, NOW + 600, lambda: False) == 24 and candle_calls(fake) == []
    fake.now += HOUR
    assert watch.update_candles(desk, source, NOW + HOUR, lambda: False) == 24
    assert len(candle_calls(fake)) == 24


def test_a_pass_that_runs_out_of_time_is_finished_by_the_next_one(stores):
    fake, source = coinbase()
    turns = iter([False] * 3 + [True] * 99)
    assert watch.update_candles(stores[1], source, NOW, lambda: next(turns)) == 3
    assert watch.update_candles(stores[1], source, NOW + 600, lambda: False) == 24


def test_a_dead_network_is_given_up_quickly(stores):
    fake, source = coinbase()
    fake.fail = [urllib.error.URLError("down")] * 99
    assert watch.update_candles(stores[1], source, NOW, lambda: False) == 0
    assert len(fake.calls) == 6                      # three coins, two attempts each
    watch.update_eurusd(stores[1], source, NOW)
    assert stores[1].get("eurusd") is None


def test_the_euro_rate_comes_from_two_btc_prices_and_is_kept_for_six_hours(stores):
    fake, source = coinbase()
    watch.update_eurusd(stores[1], source, NOW)
    assert stores[1].get("eurusd") == {"rate": pytest.approx(1.1), "ts": NOW}
    fake.calls.clear()
    watch.update_eurusd(stores[1], source, NOW + 5 * HOUR)
    assert fake.calls == []
    fake.products["BTC-EUR"] = {"price": "1"}         # nonsense is not stored
    watch.update_eurusd(stores[1], source, NOW + 7 * HOUR)
    assert stores[1].get("eurusd")["rate"] == pytest.approx(1.1)


def test_with_nothing_approved_a_pass_raises_no_signal(stores):
    fake, source = coinbase()
    r = watch.look(*stores, source, DUBLIN, clock=lambda: NOW)
    assert r == {"alerts": [], "fresh": 24, "email_problem": None}


# signals, with a strategy approved for the test only, on made-up prices
@pytest.fixture
def approved(filled):  # noqa: F811
    recording, desk = Store(filled.paths[0]), Desk(filled.paths[1])
    chosen = Approved("F-squeeze", {"timeframe": 4 * HOUR, "window": 10, "share": 0.25}, (1, -1), ("BTC", "ETH"), (), 0)
    whole = real(recording, desk, NOW, (chosen,)).engines["F-squeeze"].out.signals
    signal = [s for s in whole if s.action in ("LONG", "SHORT") and not s.blocked][-1]
    at = signal.time + 70

    def scene_at(clock):
        s = real(recording, desk, clock, (chosen,))
        s.vetoes.clear()
        return s
    for c in ("BTC", "ETH"):
        desk.db.execute("DELETE FROM candles WHERE product=? AND start>=?", (CONTRACTS[c].product_id, signal.time))
    desk.db.commit()
    return desk, scene_at, signal, at


def test_a_signal_becomes_one_alert_however_often_the_app_looks(approved):
    desk, scene_at, signal, at = approved
    first = watch.collect(scene_at(at), desk, DUBLIN)
    assert [a["title"] for a in first] == ["Paper %s %s" % (signal.action, signal.underlying)]
    assert "valid until" in first[0]["body"] and "stop" in first[0]["body"] and not first[0]["quiet"]
    assert watch.collect(scene_at(at), desk, DUBLIN) == [] == watch.collect(scene_at(at + 600), desk, DUBLIN)
    assert desk.signal(first[0]["key"])["stop"] == signal.stop


def test_a_late_alert_says_so_and_an_expired_signal_raises_none(approved):
    desk, scene_at, signal, at = approved
    assert watch.collect(scene_at(signal.time + 4 * HOUR), desk, DUBLIN) == []
    late, = watch.collect(scene_at(signal.time + 50 * 60), desk, DUBLIN)
    assert "50 minutes late" in late["body"]


def test_an_account_that_is_too_small_is_told_not_to_take_it(approved):
    desk, scene_at, signal, at = approved
    desk.change("equity_eur", 20, at)
    a, = watch.collect(scene_at(at), desk, DUBLIN)
    assert "do not take it" in a["body"]


def test_alerts_can_be_switched_off_by_kind_coin_and_strategy(approved):
    desk, scene_at, signal, at = approved
    for key, value in (("alert_signals", False), ("coins", ["ZEC"]), ("strategies_off", ["F-squeeze"])):
        before = desk.settings(at)[key]
        desk.change(key, value, at)
        assert watch.collect(scene_at(at), desk, DUBLIN) == [], key
        desk.put("set." + key, before)
    assert len(watch.collect(scene_at(at), desk, DUBLIN)) == 1


def test_a_live_check_blocks_the_alert(approved):
    desk, scene_at, signal, at = approved
    s = scene_at(at)
    s.vetoes[signal.underlying] = "CONTRACT_CHANGED"
    assert watch.collect(s, desk, DUBLIN) == []


# warnings about the owner's own trades
def test_warnings_for_an_open_trade_come_once(filled):  # noqa: F811
    recording, desk = Store(filled.paths[0]), Desk(filled.paths[1])
    price = recording.latest_snapshot(CONTRACTS["ETH"].product_id)["last"]
    d.add_entry(desk, dict(kind="taken", money="paper", coin="ETH", direction=1, contracts=1, entry=price, stop=price * 0.99, signal="s"), NOW, 1.25, None, None)
    look = lambda now: watch.collect(real(recording, desk, now, ()), desk, DUBLIN)
    assert look(NOW) == []
    recording.save_snapshot(quote("ETH", NOW + 60, price * 0.98, funding_rate=0.001, overnight_long=0.3))
    titles = [a["title"] for a in look(NOW + 61)]
    assert titles == ["ETH has reached your stop", "Funding on ETH is expensive", "Margin on ETH went up"]
    assert look(NOW + 120) == []


def test_the_weekly_pause_is_announced_only_with_an_open_trade(filled):  # noqa: F811
    recording, desk = Store(filled.paths[0]), Desk(filled.paths[1])
    before = watch.next_closure(NOW) - 2 * HOUR
    look = lambda: [a["key"].split(":")[0] for a in watch.collect(real(recording, desk, before, ()), desk, DUBLIN)]
    assert look() == []
    d.add_entry(desk, dict(kind="taken", money="paper", coin="XRP", direction=1, contracts=1, entry=2.0, stop=1.0, signal="s"), before, 1.25, None, None)
    assert look() == ["closure"] and look() == []


@pytest.mark.parametrize("clock,quiet", [("21:59", False), ("22:00", True), ("03:00", True), ("06:59", True), ("07:00", False)])
def test_quiet_hours_cross_midnight_in_local_time(clock, quiet):
    h, m = map(int, clock.split(":"))
    ts = 1_800_000_000 // DAY * DAY + h * HOUR + m * 60           # January, when Dublin is on UTC
    assert quiet_now({"on": True, "from": "22:00", "to": "07:00"}, DUBLIN, ts) is quiet
    assert not quiet_now({"on": False, "from": "22:00", "to": "07:00"}, DUBLIN, ts)


def test_quiet_hours_within_one_day():
    noon = 1_800_000_000 // DAY * DAY + 12 * HOUR
    assert quiet_now({"on": True, "from": "09:00", "to": "17:00"}, DUBLIN, noon)
    assert not quiet_now({"on": True, "from": "13:00", "to": "17:00"}, DUBLIN, noon)


# email
KEY, TO = "re_abcdefgh_12345678", "me@example.com"


def test_each_alert_is_mailed_once_and_a_failure_is_retried(stores):
    desk, sent = stores[1], []
    desk.raise_alert("a", NOW, "T", "B")
    down = lambda *a: (_ for _ in ()).throw(urllib.error.URLError("x"))
    assert watch.mail_out(desk, KEY, TO, DUBLIN, NOW, down) == "EMAIL_NO_CONNECTION"
    assert watch.mail_out(desk, KEY, TO, DUBLIN, NOW, lambda *a: sent.append(a)) is None
    assert watch.mail_out(desk, KEY, TO, DUBLIN, NOW, lambda *a: sent.append(a)) is None
    (key, to, title, body, dedupe), = sent
    assert (key, to, title, dedupe) == (KEY, TO, "T", "a") and body.startswith("B") and "not a stop order" in body


def test_a_refused_key_is_reported_and_old_alerts_are_not_mailed(stores):
    desk = stores[1]
    desk.raise_alert("old", NOW - 2 * DAY, "T", "B")
    refuse = lambda *a: (_ for _ in ()).throw(urllib.error.HTTPError("u", 401, "no", {}, None))
    assert watch.mail_out(desk, KEY, TO, DUBLIN, NOW, refuse) is None
    desk.raise_alert("new", NOW, "T", "B")
    assert watch.mail_out(desk, KEY, TO, DUBLIN, NOW, refuse) == "EMAIL_REFUSED_401"


@pytest.mark.parametrize("key,to", [("", TO), ("sk_x", TO), (KEY + "\nX: y", TO), (KEY, "a@b"), (KEY, "a@b.com, c@d.com"), (KEY, "")])
def test_email_needs_a_plausible_key_and_one_address(stores, key, to):
    stores[1].raise_alert("a", NOW, "T", "B")
    assert watch.mail_out(stores[1], key, to, DUBLIN, NOW, lambda *a: pytest.fail("sent")) is None
    assert watch.test_email("en", key, to) in ("BAD_KEY", "BAD_ADDRESS")


def test_both_languages_have_the_same_texts_and_placeholders():
    import string
    fields = lambda t: {f for _, f, _, _ in string.Formatter().parse(t) if f}
    en, ro = watch.TEXTS["en"], watch.TEXTS["ro"]
    assert en.keys() == ro.keys()
    for k in en:
        assert fields(ro[k]) <= fields(en[k]) and fields(en[k]) - fields(ro[k]) <= {"reason"}, k


def test_the_entry_used_by_the_app_survives_an_unknown_time_zone(tmp_path, monkeypatch):
    fake, _ = coinbase()
    monkeypatch.setattr(watch, "Connection", lambda: type("C", (), {"__call__": lambda s, u: fake(u), "close": lambda s: None})())
    monkeypatch.setattr(watch, "CoinbasePublic", lambda c, attempts: CoinbasePublic(c, clock=lambda: fake.now, sleep=lambda s: None))
    r = json.loads(watch.pass_once(str(tmp_path / "m"), str(tmp_path / "s"), "ro-RO", "Mars/Base", "", ""))
    assert r["alerts"] == []
