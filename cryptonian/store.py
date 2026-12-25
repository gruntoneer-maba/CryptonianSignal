"""SQLite storage. The database holds market data, so it must never be committed or published."""
from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Union

from .bars import Bar
from .coinbase import Snapshot

_SCHEMA = """
CREATE TABLE IF NOT EXISTS candles(
  product TEXT, start INTEGER, open REAL, high REAL, low REAL, close REAL, volume REAL, saved INTEGER,
  PRIMARY KEY(product, start)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS snapshots(%s, PRIMARY KEY(product_id, ts)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS funding(
  product TEXT, funding_time INTEGER, rate REAL, first_seen INTEGER, PRIMARY KEY(product, funding_time)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS fetched(product TEXT PRIMARY KEY, since INTEGER);
CREATE TABLE IF NOT EXISTS incidents(
  id INTEGER PRIMARY KEY, ts INTEGER, product TEXT, code TEXT, detail TEXT);
""" % ", ".join(Snapshot._fields)


class Store:
    def __init__(self, path: Union[str, Path]):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), timeout=30)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.executescript(_SCHEMA)

    def close(self) -> None:
        self.db.close()

    def save_candles(self, product: str, bars: Sequence[Bar], now: int) -> int:
        """Insert new candles, replace revised ones and log each revision. Returns the number inserted."""
        added = 0
        with self.db:
            for b in bars:
                old = self.db.execute("SELECT start,open,high,low,close,volume FROM candles WHERE product=? AND start=?",
                                      (product, b.start)).fetchone()
                if old is None:
                    added += 1
                elif tuple(old) == tuple(b):
                    continue
                else:
                    self._incident(now, product, "CANDLE_REVISED", "%s became %s" % (tuple(old), tuple(b)))
                self.db.execute("INSERT OR REPLACE INTO candles VALUES(?,?,?,?,?,?,?,?)", (product, *b, now))
        return added

    def candles(self, product: str, start: int = 0, end: int = 1 << 60) -> List[Bar]:
        rows = self.db.execute("SELECT start,open,high,low,close,volume FROM candles "
                               "WHERE product=? AND start>=? AND start<? ORDER BY start", (product, start, end))
        return [Bar(*r) for r in rows]

    def last_candle(self, product: str) -> Optional[int]:
        return self.db.execute("SELECT max(start) FROM candles WHERE product=?", (product,)).fetchone()[0]

    def fetched_since(self, product: str) -> Optional[int]:
        """Start of the full history download, or None if it never finished."""
        r = self.db.execute("SELECT since FROM fetched WHERE product=?", (product,)).fetchone()
        return r[0] if r else None

    def mark_fetched(self, product: str, since: int) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO fetched VALUES(?,?)", (product, since))

    def candle_count(self, product: str) -> int:
        return self.db.execute("SELECT count(*) FROM candles WHERE product=?", (product,)).fetchone()[0]

    def save_snapshot(self, s: Snapshot) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO snapshots VALUES(%s)" % ",".join("?" * len(s)), s)
            if s.funding_rate is None or s.funding_time is None:
                return
            old = self.db.execute("SELECT rate FROM funding WHERE product=? AND funding_time=?",
                                  (s.product_id, s.funding_time)).fetchone()
            if old is None:
                self.db.execute("INSERT INTO funding VALUES(?,?,?,?)", (s.product_id, s.funding_time, s.funding_rate, s.ts))
            elif old[0] != s.funding_rate:
                self._incident(s.ts, s.product_id, "FUNDING_REVISED", "%s became %s" % (old[0], s.funding_rate))
                self.db.execute("UPDATE funding SET rate=? WHERE product=? AND funding_time=?",
                                (s.funding_rate, s.product_id, s.funding_time))

    def merge(self, path: str) -> int:
        """Add another recorder's snapshots, funding and incidents. Returns the number of new snapshots."""
        other = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
        try:
            rows = other.execute("SELECT %s FROM snapshots ORDER BY ts" % ",".join(Snapshot._fields)).fetchall()
            funding = other.execute("SELECT product, funding_time, rate, first_seen FROM funding").fetchall()
            incidents = other.execute("SELECT ts, product, code, detail FROM incidents ORDER BY id").fetchall()
        finally:
            other.close()
        before = self.count("snapshots")
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO snapshots VALUES(%s)" % ",".join("?" * len(Snapshot._fields)), rows)
            self.db.executemany("INSERT OR IGNORE INTO funding VALUES(?,?,?,?)", funding)
            self.db.executemany("INSERT INTO incidents(ts,product,code,detail) SELECT ?1,?2,?3,?4 WHERE NOT EXISTS "
                                "(SELECT 1 FROM incidents WHERE ts=?1 AND product=?2 AND code=?3 AND detail=?4)", incidents)
        return self.count("snapshots") - before

    def funding(self, product: str) -> Dict[int, float]:
        return dict(tuple(r) for r in self.db.execute(
            "SELECT funding_time, rate FROM funding WHERE product=? ORDER BY funding_time", (product,)))

    def latest_snapshot(self, product: str) -> Optional[Dict[str, Any]]:
        r = self.db.execute("SELECT * FROM snapshots WHERE product_id=? ORDER BY ts DESC LIMIT 1", (product,)).fetchone()
        return dict(r) if r else None

    def recorded(self, product: str, column: str) -> List[float]:
        if column not in Snapshot._fields:
            raise ValueError(column)
        return [r[0] for r in self.db.execute(
            "SELECT %s FROM snapshots WHERE product_id=? AND %s IS NOT NULL ORDER BY ts" % (column, column), (product,))]

    def quote_days(self, product: str, hours: int = 20) -> int:
        """Days (UTC) on which a spread was recorded in at least `hours` different hours."""
        return self.db.execute("SELECT count(*) FROM (SELECT CAST(ts AS INTEGER) / 86400 AS day FROM snapshots WHERE product_id=? "
                               "AND spread_bps IS NOT NULL GROUP BY day HAVING count(DISTINCT CAST(ts AS INTEGER) / 3600) >= ?)",
                               (product, hours)).fetchone()[0]

    def log(self, ts: int, product: str, code: str, detail: str) -> None:
        with self.db:
            self._incident(ts, product, code, detail)

    def _incident(self, ts: int, product: str, code: str, detail: str) -> None:
        self.db.execute("INSERT INTO incidents(ts,product,code,detail) VALUES(?,?,?,?)", (ts, product, code, detail))

    def incidents(self) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT * FROM incidents ORDER BY id")]

    def count(self, table: str) -> int:
        if table not in ("candles", "snapshots", "funding", "incidents"):
            raise ValueError(table)
        return self.db.execute("SELECT count(*) FROM " + table).fetchone()[0]
