import urllib.error

from cryptonian.bars import HOUR, Bar
from cryptonian.coinbase import CoinbasePublic
from cryptonian.recorder import Recorder, status
from cryptonian.store import Store
from tests.fakes import FakeCoinbase, product
from tests.specs import BTC, ETH

BIP, ETP = "BIP-20DEC30-CDE", "ETP-20DEC30-CDE"
PAIR = (BTC, ETH)


def setup(tmp_path, **kw):
    fake = FakeCoinbase(**kw)
    store = Store(tmp_path / "t.sqlite")
    src = CoinbasePublic(transport=fake, clock=lambda: fake.now, sleep=lambda s: None)
    return fake, store, Recorder(src, store, clock=lambda: fake.now, specs=PAIR, backfill_hours=48)


def test_candles_survive_a_restart_and_are_not_duplicated(tmp_path):
    s = Store(tmp_path / "a.sqlite")
    bars = [Bar(0, 1, 2, 1, 2, 3), Bar(HOUR, 2, 2, 2, 2, 1)]
    assert s.save_candles("X", bars, now=9_000) == 2
    assert s.save_candles("X", bars, now=9_000) == 0
    s.close()
    assert Store(tmp_path / "a.sqlite").candles("X") == bars


def test_a_revised_candle_is_kept_and_logged(tmp_path):
    s = Store(tmp_path / "a.sqlite")
    s.save_candles("X", [Bar(0, 1, 2, 1, 2, 3)], now=1)
    s.save_candles("X", [Bar(0, 1, 5, 1, 2, 3)], now=2)
    assert s.candles("X")[0].high == 5
    assert [i["code"] for i in s.incidents()] == ["CANDLE_REVISED"]


def test_candle_range_end_is_exclusive(tmp_path):
    s = Store(tmp_path / "a.sqlite")
    s.save_candles("X", [Bar(i * HOUR, 1, 1, 1, 1, 1) for i in range(4)], now=1)
    assert [b.start for b in s.candles("X", HOUR, 3 * HOUR)] == [HOUR, 2 * HOUR]


def test_recorder_stores_snapshot_and_one_funding_row_per_hour(tmp_path):
    fake, store, rec = setup(tmp_path)
    rec.tick()
    fake.now += 60
    rec.tick()
    assert store.count("snapshots") == 4  # two products, two minutes
    assert store.funding(BIP) == {997_200: 0.00001}


def test_changed_funding_for_the_same_hour_is_logged(tmp_path):
    fake, store, rec = setup(tmp_path)
    rec.tick()
    fake.products[BIP] = product(funding="0.00009")
    fake.now += 60
    rec.tick()
    assert "FUNDING_REVISED" in [i["code"] for i in store.incidents()]
    assert store.funding(BIP) == {997_200: 0.00009}


def test_recorder_fills_candles_missed_while_it_was_off(tmp_path):
    fake, store, rec = setup(tmp_path)
    rec.tick()
    fake.now += 10 * HOUR
    Recorder(rec.source, store, clock=lambda: fake.now, specs=PAIR, backfill_hours=48).tick()  # restarted process
    starts = [b.start for b in store.candles(BIP)]
    assert starts == list(range(starts[0], starts[-1] + 1, HOUR))
    assert starts[-1] == (fake.now // HOUR - 1) * HOUR
    assert "RECORDER_GAP" in [i["code"] for i in store.incidents()]


def test_one_failing_product_does_not_stop_the_other(tmp_path):
    fake, store, rec = setup(tmp_path)
    del fake.products[BIP]
    rec.tick()
    assert store.latest_snapshot(ETP) is not None
    assert "SNAPSHOT_FAILED" in [i["code"] for i in store.incidents()]


def test_outage_is_logged_and_recording_resumes(tmp_path):
    fake, store, rec = setup(tmp_path)
    fake.fail = [urllib.error.URLError("down")] * 50
    rec.tick()
    assert store.latest_snapshot(BIP) is None
    fake.fail = []
    fake.now += 60
    rec.tick()
    assert store.latest_snapshot(BIP)["ts"] == fake.now


def test_status_reports_ok_stale_and_never_started(tmp_path):
    fake, store, rec = setup(tmp_path)
    assert status(store, fake.now, PAIR)[0] is False
    rec.tick()
    assert status(store, fake.now + 120, PAIR)[0] is True
    ok, text = status(store, fake.now + 600, PAIR)
    assert ok is False and "STALE" in text


def test_clock_drift_and_contract_change_are_logged_once(tmp_path):
    fake, store, rec = setup(tmp_path, server_offset=30)
    fake.products[BIP] = product(tick="1")
    for _ in range(3):
        rec.tick()
        fake.now += 60
    logged = sorted((i["product"], i["code"]) for i in store.incidents())
    assert logged == [(BIP, "CLOCK_DRIFT"), (BIP, "CONTRACT_CHANGED"), (ETP, "CLOCK_DRIFT")]


def test_a_slow_network_is_not_mistaken_for_clock_drift(tmp_path):
    fake, store, rec = setup(tmp_path)
    fetch = fake.__call__

    def slow(url):
        fake.now += 20
        return fetch(url)

    rec.source._transport = slow
    rec.tick()
    assert "CLOCK_DRIFT" not in [i["code"] for i in store.incidents()]
