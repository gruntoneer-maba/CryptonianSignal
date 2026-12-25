"""The recorder as the Android app runs it: light on data and battery, and it copes with gaps.

It saves the same things as `recorder`, except candles, which can be downloaded later from anywhere.
The app calls `tick`, `state` and `save`; everything else is ordinary, testable Python.
"""
from __future__ import annotations

import gzip
import http.client
import json
import os
import re
import shutil
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError, server_clock
from .contracts import CONTRACTS, ContractSpec
from .health import check_contract, check_live
from .recorder import Recorder
from .store import Store

STALLED = 45 * 60      # warn after this long without a quote
HOURS_NEEDED = 20      # a UTC day is complete when this many of its hours have a quote


class Connection:
    """GET over one compressed connection. Without this a pass costs several times more mobile data."""

    def __init__(self) -> None:
        self._conn: Optional[http.client.HTTPConnection] = None
        self._host = ""

    def __call__(self, url: str) -> Tuple[Any, Optional[int]]:
        u = urllib.parse.urlsplit(url)
        if self._conn is None or self._host != u.netloc:
            self.close()
            kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
            self._conn, self._host = kind(u.netloc, timeout=20), u.netloc
        try:
            self._conn.request("GET", u.path + ("?" + u.query if u.query else ""), headers={
                "User-Agent": "research-client", "Cache-Control": "no-cache", "Accept-Encoding": "gzip"})
            r = self._conn.getresponse()
            body = r.read()
        except (http.client.HTTPException, OSError) as e:
            self.close()
            raise OSError("connection failed: %r" % e) from e
        if r.status != 200:
            raise urllib.error.HTTPError(url, r.status, r.reason, r.headers, None)
        if r.getheader("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
        return json.loads(body), server_clock(r.getheader("Date"))

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


class PhoneRecorder(Recorder):
    def tick(self) -> int:
        """Save one quote for each contract. Returns how many were saved."""
        now, saved = int(self._clock()), 0
        try:
            found = self.source.live([s.product_id for s in self.specs])
        except DataError as e:
            self._report(now, "ALL", [("SNAPSHOT_FAILED", str(e))])
            return 0
        self._report(now, "ALL", [])
        for spec in self.specs:
            r = found[spec.product_id]
            if isinstance(r, DataError):
                self._report(now, spec.product_id, [("SNAPSHOT_FAILED", str(r))])
                continue
            snap, terms = r
            self.store.save_snapshot(snap)
            saved += 1
            issues = check_contract(spec, terms) + check_live(snap.ts, snap.ts, STALLED, snap.server_time)
            self._report(now, spec.product_id, [(i.code, i.detail) for i in issues])
        return saved


def complete_days(store: Store, product: str) -> int:
    """UTC days on which at least 20 of the 24 hours have a two-sided quote."""
    return store.db.execute(
        "SELECT count(*) FROM (SELECT 1 FROM snapshots WHERE product_id=? AND spread_bps IS NOT NULL "
        "GROUP BY ts/? HAVING count(DISTINCT ts/?) >= ?)", (product, DAY, HOUR, HOURS_NEEDED)).fetchone()[0]


def summary(store: Store, now: float, specs: Sequence[ContractSpec] = tuple(CONTRACTS.values())) -> Dict[str, Any]:
    last = store.db.execute("SELECT max(t) FROM (SELECT max(ts) t FROM snapshots GROUP BY product_id)").fetchone()[0]
    if last is None:
        return {"last": None, "coins": 0, "days": 0, "stalled": False}
    coins = sum(1 for s in specs if ((store.latest_snapshot(s.product_id) or {}).get("ts") or 0) >= last - 60)
    return {"last": last, "coins": coins, "days": min(complete_days(store, s.product_id) for s in specs),
            "stalled": now - last > STALLED}


def export(store: Store, path: str) -> None:
    """A compressed, consistent copy of the database, safe to make while recording."""
    plain = path + ".tmp"
    try:
        copy = sqlite3.connect(plain)
        try:
            store.db.backup(copy)
        finally:
            copy.close()
        with open(plain, "rb") as f, gzip.open(path, "wb") as out:
            shutil.copyfileobj(f, out)
    finally:
        if os.path.exists(plain):
            os.remove(plain)


def watchdog_ok(url: str) -> bool:
    """Only healthchecks.io ping addresses. Nothing else is ever contacted besides Coinbase."""
    return re.fullmatch(r"https://hc-ping\.com/[0-9a-f-]{36}", url or "") is not None


def _ping(url: str) -> None:
    urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research-client"}), timeout=10).close()


def run_once(rec: PhoneRecorder, watchdog: str = "", ping: Callable[[str], None] = _ping) -> Dict[str, Any]:
    saved = rec.tick()
    if saved and watchdog_ok(watchdog):
        try:
            ping(watchdog)
        except OSError:
            pass  # the watchdog raises the alarm by itself when it hears nothing
    return {"saved": saved, **summary(rec.store, rec._clock(), rec.specs)}


# What the app calls. Each call opens its own store, because SQLite connections belong to one thread.
_problems: Dict[str, Any] = {}  # already logged and still present, kept between passes

def tick(db: str, watchdog: str) -> str:
    connection, store = Connection(), Store(db)
    try:
        rec = PhoneRecorder(CoinbasePublic(connection, attempts=3), store)
        rec._open = _problems
        return json.dumps(run_once(rec, watchdog))
    finally:
        connection.close()
        store.close()


def state(db: str) -> str:
    store = Store(db)
    try:
        return json.dumps(summary(store, time.time()))
    finally:
        store.close()


def save(db: str, path: str) -> None:
    store = Store(db)
    try:
        export(store, path)
    finally:
        store.close()
