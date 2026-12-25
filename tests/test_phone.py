import gzip
import http.server
import json
import sqlite3
import threading
import urllib.error

import pytest

from cryptonian import phone
from cryptonian.bars import DAY, HOUR
from cryptonian.cli import main
from cryptonian.coinbase import CoinbasePublic
from cryptonian.store import Store
from tests.fakes import FakeCoinbase, product
from tests.specs import BTC, ETH

BIP, ETP = "BIP-20DEC30-CDE", "ETP-20DEC30-CDE"
START = 100 * DAY


def recorder(tmp_path, **kw):
    fake = FakeCoinbase(now=START, **kw)
    src = CoinbasePublic(transport=fake, clock=lambda: fake.now, sleep=lambda s: None)
    return fake, phone.PhoneRecorder(src, Store(tmp_path / "p.sqlite"), clock=lambda: fake.now, specs=(BTC, ETH))


def test_a_pass_saves_every_contract_without_downloading_candles(tmp_path):
    fake, rec = recorder(tmp_path)
    assert rec.tick() == 2
    assert rec.store.count("snapshots") == 2 and rec.store.count("candles") == 0
    assert not [u for u in fake.calls if "candles" in u]


def test_a_failed_pass_saves_nothing_and_the_next_one_recovers(tmp_path):
    fake, rec = recorder(tmp_path)
    fake.fail = [urllib.error.URLError("no signal")] * 5
    assert rec.tick() == 0
    assert len(fake.calls) == 5  # it gives up after the first request, instead of trying every contract
    fake.now += 600
    assert rec.tick() == 2
    assert [i["code"] for i in rec.store.incidents()] == ["SNAPSHOT_FAILED"]


def test_a_changed_contract_is_logged_once(tmp_path):
    fake, rec = recorder(tmp_path)
    fake.products[BIP] = product(tick="1")
    for _ in range(3):
        rec.tick()
        fake.now += 600
    assert [(i["product"], i["code"]) for i in rec.store.incidents()] == [(BIP, "CONTRACT_CHANGED")]


def test_a_day_counts_only_when_most_of_its_hours_have_a_quote(tmp_path):
    fake, rec = recorder(tmp_path)
    for day, hours in ((0, 24), (1, 20), (2, 19), (3, 5)):
        for h in range(hours):
            fake.now = START + day * DAY + h * HOUR
            rec.tick()
    assert phone.complete_days(rec.store, BIP) == 2


def test_hours_without_a_two_sided_quote_do_not_count(tmp_path):
    fake, rec = recorder(tmp_path)
    for h in range(24):
        fake.now = START + h * HOUR
        rec.tick()
    rec.store.db.execute("UPDATE snapshots SET spread_bps=NULL WHERE ts < ?", (START + 5 * HOUR,))
    assert phone.complete_days(rec.store, BIP) == 0


def test_summary_reports_the_worst_covered_contract_and_warns_when_stalled(tmp_path):
    fake, rec = recorder(tmp_path)
    assert phone.summary(rec.store, fake.now, (BTC, ETH)) == {"last": None, "coins": 0, "days": 0, "stalled": False}
    for h in range(24):
        fake.now = START + h * HOUR
        rec.tick()
    assert phone.summary(rec.store, fake.now + 60, (BTC, ETH)) == {"last": fake.now, "coins": 2, "days": 1, "stalled": False}
    rec.store.db.execute("DELETE FROM snapshots WHERE product_id=?", (ETP,))
    late = phone.summary(rec.store, fake.now + 3_600, (BTC, ETH))
    assert (late["days"], late["stalled"]) == (0, True)


def test_export_and_import_round_trip_without_duplicates(tmp_path, capsys):
    fake, rec = recorder(tmp_path)
    rec.tick()
    fake.now += HOUR
    fake.products[BIP] = product(funding="0.00002", funding_time="1970-04-11T01:00:00Z")
    rec.tick()
    rec.store.log(fake.now, BIP, "NOTE", "x")
    phone.export(rec.store, str(tmp_path / "out.sqlite.gz"))
    target = str(tmp_path / "pc.sqlite")
    for _ in range(2):
        assert main(["--db", target, "import", str(tmp_path / "out.sqlite.gz")]) == 0
    pc = Store(target)
    assert pc.count("snapshots") == 4
    assert pc.funding(BIP) == rec.store.funding(BIP) and len(pc.funding(BIP)) == 2
    assert [i["code"] for i in pc.incidents()] == ["NOTE"]
    assert "4 new" in capsys.readouterr().out


def test_export_includes_the_latest_writes_while_recording_goes_on(tmp_path):
    fake, rec = recorder(tmp_path)
    rec.tick()
    out = tmp_path / "o.gz"
    phone.export(rec.store, str(out))
    (tmp_path / "o.sqlite").write_bytes(gzip.decompress(out.read_bytes()))
    assert sqlite3.connect(str(tmp_path / "o.sqlite")).execute("SELECT count(*) FROM snapshots").fetchone()[0] == 2


def test_import_refuses_a_file_that_is_not_a_recording(tmp_path):
    for name, body in (("a", b"hello"), ("b.gz", gzip.compress(b"hello")), ("c.gz", b"\x1f\x8bbroken")):
        (tmp_path / name).write_bytes(body)
        assert main(["--db", str(tmp_path / "pc.sqlite"), "import", str(tmp_path / name)]) == 1
    sqlite3.connect(str(tmp_path / "d")).execute("CREATE TABLE snapshots(x)")
    assert main(["--db", str(tmp_path / "pc.sqlite"), "import", str(tmp_path / "d")]) == 1


@pytest.mark.parametrize("url", ["", "http://hc-ping.com/x", "https://example.com/x", "https://hc-ping.com.evil.test/x", "file:///etc/passwd"])
def test_only_the_watchdog_address_is_ever_called(url):
    assert phone.watchdog_ok(url) is False


def test_a_healthchecks_address_is_accepted():
    assert phone.watchdog_ok("https://hc-ping.com/123e4567-e89b-12d3-a456-426614174000")


def test_the_watchdog_hears_only_about_passes_that_saved_something(tmp_path):
    fake, rec = recorder(tmp_path)
    heard, url = [], "https://hc-ping.com/123e4567-e89b-12d3-a456-426614174000"
    phone.run_once(rec, url, heard.append)
    fake.fail = [urllib.error.URLError("no signal")] * 5
    fake.now += 600
    phone.run_once(rec, url, heard.append)
    assert heard == [url]


def test_a_dead_watchdog_does_not_stop_recording(tmp_path):
    def broken(url):
        raise OSError("down")
    _, rec = recorder(tmp_path)
    assert phone.run_once(rec, "https://hc-ping.com/123e4567-e89b-12d3-a456-426614174000", broken)["saved"] == 2


class Server(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    connections = 0

    def setup(self):
        type(self).connections += 1
        super().setup()

    def do_GET(self):
        if self.path.endswith("missing"):
            self.send_response(404)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")
            return
        assert self.headers["Accept-Encoding"] == "gzip"
        body = gzip.compress(json.dumps({"path": self.path}).encode())
        self.send_response(200)
        self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        self.close_connection = self.path.endswith("last")

    def log_message(self, *a):
        pass


def test_one_compressed_connection_is_reused_and_reopened_when_dropped():
    Server.connections = 0
    s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Server)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % s.server_port
    get = phone.Connection()
    assert get(base + "/a?x=1")[0] == {"path": "/a?x=1"}
    with pytest.raises(urllib.error.HTTPError):
        get(base + "/missing")
    get(base + "/last")
    assert Server.connections == 1
    with pytest.raises(OSError):  # the server hung up; the adapter retries after this
        get(base + "/b")
    assert get(base + "/b")[0] == {"path": "/b"}
    assert Server.connections == 2
    s.shutdown()
    s.server_close()


def test_losing_the_network_halfway_ends_the_pass_quickly(tmp_path):
    fake = FakeCoinbase(now=START)
    fake.products = {"P%d" % i: product("P%d" % i) for i in range(24)}
    src = CoinbasePublic(transport=lambda url: fake(url) if len(fake.calls) < 5 else lost(), clock=lambda: fake.now,
                         sleep=lambda s: None, attempts=3)
    tries = []

    def lost():
        tries.append(1)
        raise urllib.error.URLError("no signal")

    found = src.live(list(fake.products))
    assert len(found) == 24 and sum(not isinstance(r, Exception) for r in found.values()) == 4
    assert len(tries) == 9  # three contracts, three attempts each


def test_a_lasting_problem_is_logged_once_although_every_pass_starts_afresh(tmp_path, monkeypatch):
    fake = FakeCoinbase(now=START)
    fake.products = {s.product_id: product(s.product_id, tick="7") for s in (BTC, ETH)}
    monkeypatch.setattr(phone, "Connection", lambda: type("C", (), {"__call__": lambda self, u: fake(u), "close": lambda self: None})())
    db = str(tmp_path / "p.sqlite")
    for _ in range(3):
        phone.tick(db, "")
    codes = [i["code"] for i in Store(db).incidents() if i["product"] == BIP]
    assert codes.count("CONTRACT_CHANGED") == 1
