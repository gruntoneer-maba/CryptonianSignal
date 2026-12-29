"""Past prices and trades of Coinbase spot coins, delisted ones included, for the spike test. Reads public data only.

Every answer from Coinbase is kept on disk, so a second run needs no network and gives the same result.
"""
from __future__ import annotations

import json
import re
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import zlib
from bisect import bisect_left, bisect_right
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple, Union

from .bars import DAY, HOUR, Bar
from .spikes import MINUTE
from .spot import TIED

BASE = "https://api.exchange.coinbase.com"
OTHER = "https://api.coinbase.com/api/v3/brokerage/market"      # the same candles, but only for coins still traded
WIDTHS = {60: "ONE_MINUTE", 300: "FIVE_MINUTE", 3600: "ONE_HOUR", 86400: "ONE_DAY"}
CANDLES = re.compile(r"/products/([A-Z0-9]+-USD)/candles\?granularity=(\d+)&start=(\d+)&end=(\d+)")
# Besides the app's list: coins tied to a currency that are gone from Coinbase, and names that say "wrapped" or "staked".
ALSO_TIED = frozenset("UST MUSD BUSD GYEN RAI".split())
TIED_WORD = re.compile(r"\b(wrapped|staked)\b", re.I)
TAKER_BUYS = {"BUY": False, "SELL": True}     # the side of the offer that was waiting, checked against the first address
PAGE = 1000                # trades in one answer
BLOCK = 300                # candles in one answer
FIRST_DAY = 1_577_836_800  # 2020-01-01. Older coins are simply old


class Trade(NamedTuple):
    t: float
    price: float
    size: float
    buy: bool              # the buyer took the price that was offered


class Unavailable(Exception):
    """Coinbase did not answer, or not in the expected form."""


def when(text: str) -> float:
    """Seconds since 1970 of a time such as 2024-03-01T10:00:00.123456Z."""
    whole, _, rest = text.rstrip("Z").partition(".")
    day, clock = whole.split("T")
    y, m, d = (int(x) for x in day.split("-"))
    h, n, s = (int(x) for x in clock.split(":"))
    y -= m <= 2                                          # days since 1970, without the slow standard library
    era = y // 400
    of_era = y - era * 400
    of_year = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    days = era * 146_097 + of_era * 365 + of_era // 4 - of_era // 100 + of_year - 719_468
    return days * DAY + h * HOUR + n * MINUTE + s + (float("0." + rest) if rest else 0.0)


class Archive:
    """Answers from Coinbase, asked for once and kept."""

    def __init__(self, path: Union[str, Path], per_second: float = 8.0, offline: bool = False):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=OFF")
        self.db.execute("CREATE TABLE IF NOT EXISTS answers(path TEXT PRIMARY KEY, body BLOB)")
        self.lock, self.turn = threading.Lock(), threading.Lock()
        self.gap, self.offline, self.asked, self.unsaved = 1 / per_second, offline, 0, 0
        self.next = {BASE: 0.0, OTHER: 0.0}                    # each address has its own limit of requests a second
        self.traded: frozenset = frozenset()                   # coins for which the second address answers too

    def get(self, path: str) -> Any:
        with self.lock:
            row = self.db.execute("SELECT body FROM answers WHERE path=?", (path,)).fetchone()
        if row:
            return json.loads(zlib.decompress(row[0]))
        if self.offline:
            raise Unavailable("not on disk: " + path)
        body = self._ask(path)
        answer = json.loads(body)
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO answers VALUES(?,?)", (path, zlib.compress(body, 6)))
            self.unsaved += 1
            if self.unsaved >= 200:
                self.db.commit()
                self.unsaved = 0
        return answer

    def has(self, path: str) -> bool:
        """Is this answer on disk already? Asking for it again must not depend on which address is free."""
        with self.lock:
            return self.db.execute("SELECT 1 FROM answers WHERE path=?", (path,)).fetchone() is not None

    def free(self) -> str:
        """The address that can be asked soonest."""
        with self.turn:
            return min((OTHER, BASE), key=lambda host: self.next[host])

    def _ask(self, path: str) -> bytes:
        error: Optional[Exception] = None
        candles = CANDLES.fullmatch(path)
        both = candles is not None and candles[1] in self.traded
        for attempt in range(6):
            with self.turn:
                host = OTHER if path.startswith(OTHER) or both and self.next[OTHER] < self.next[BASE] else BASE
                pause = self.next[host] - time.monotonic()
                self.next[host] = max(self.next[host], time.monotonic()) + self.gap
                self.asked += 1
            if pause > 0:
                time.sleep(pause)
            try:
                url = path if path.startswith(OTHER) else BASE + path if host == BASE else "%s/products/%s/candles?granularity=%s&start=%s&end=%s&limit=%d" % (
                    OTHER, candles[1], WIDTHS[int(candles[2])], candles[3], candles[4], BLOCK)
                with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "research-client"}), timeout=30) as r:
                    body = r.read()
                if host == BASE or path.startswith(OTHER):
                    return body
                return json.dumps([[int(c["start"])] + [float(c[k]) for k in ("low", "high", "open", "close", "volume")]
                                   for c in json.loads(body)["candles"]]).encode()
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return b"[]"
                error = e
            except OSError as e:
                error = e
            except (KeyError, ValueError) as e:                 # an unfinished answer from the second address
                error, both = e, False
            time.sleep(2 ** attempt)
        raise Unavailable("%s: %r" % (path, error))

    def close(self) -> None:
        self.db.commit()
        self.db.close()


def coins(archive: Archive) -> List[str]:
    """Every coin with a dollar pair, delisted ones included, without those tied to something else."""
    names = {c["id"]: c.get("name") or "" for c in archive.get("/currencies")}
    archive.traded = frozenset(p["id"] for p in archive.get("/products") if p["status"] == "online")
    return sorted(p["base_currency"] for p in archive.get("/products") if p["quote_currency"] == "USD"
                  and p["base_currency"] not in TIED | ALSO_TIED and not TIED_WORD.search(names.get(p["base_currency"], "")))


class History:
    """One coin's past. Nothing after `end` can be read through it."""

    def __init__(self, archive: Archive, coin: str, end: int):
        self.archive, self.coin, self.end = archive, coin, end
        self.pages: Dict[int, List[Tuple[int, Trade]]] = {}    # by the lowest id asked below
        self.known: List[Tuple[float, int]] = []               # (time, id) of trades seen so far, for faster searching
        self._days: Optional[Dict[int, Bar]] = None
        self._blocks: Dict[Tuple[int, int], Dict[int, Bar]] = {}
        self._last: Optional[int] = None

    # Candles --------------------------------------------------------------------------------------
    def block(self, width: int, start: int) -> Dict[int, Bar]:
        key = (width, start)
        if key not in self._blocks:
            if len(self._blocks) > 400:
                self._blocks.clear()
            last = min(start + (BLOCK - 1) * width, self.end - width)
            rows = [] if last < start else self.archive.get("/products/%s-USD/candles?granularity=%d&start=%d&end=%d" % (self.coin, width, start, last))
            if not isinstance(rows, list):
                raise Unavailable("%s: unexpected candles" % self.coin)
            self._blocks[key] = {int(t): Bar(int(t), float(o), float(h), float(l), float(c), float(v))
                                 for t, l, h, o, c, v in rows if start <= t <= last and not (width == HOUR and self._wrong(int(t), float(v)))}
        return self._blocks[key]

    def _wrong(self, t: int, volume: float) -> bool:
        """In place of a first hour without trades, Coinbase can answer with the candle of the whole week or month, so with prices
        from the future. It holds more trading than its day."""
        if t % DAY or t < FIRST_DAY:
            return False
        day = self.days().get(t)
        return day is None or volume > 1.02 * day.volume

    def days(self) -> Dict[int, Bar]:
        if self._days is None:
            found: Dict[int, Bar] = {}
            for start in range(FIRST_DAY, self.end, BLOCK * DAY):
                found.update(self.block(DAY, start))
            self._days = found
        return self._days

    def bar(self, width: int, t: int) -> Optional[Bar]:
        t -= t % width
        size = 288 * width                     # hours in blocks of 12 days, minutes in blocks of 4.8 hours
        return self.block(width, t - t % size).get(t)

    # Trades ---------------------------------------------------------------------------------------
    def _page_path(self, below: int) -> str:
        return "/products/%s-USD/trades?limit=%d&after=%d" % (self.coin, PAGE, below)

    def _page(self, below: int) -> List[Tuple[int, Trade]]:
        """Up to 1,000 trades with ids below `below`, oldest first."""
        if below not in self.pages:
            if len(self.pages) > 200:
                self.pages.clear()
            rows = self.archive.get(self._page_path(below))
            if not isinstance(rows, list):
                raise Unavailable("%s: unexpected trades" % self.coin)
            page = sorted((int(r["trade_id"]), Trade(when(r["time"]), float(r["price"]), float(r["size"]), r["side"] == "sell")) for r in rows)
            self.pages[below] = page
            for i, x in (page[:1] + page[-1:]):
                at = bisect_left(self.known, (x.t, i))
                if at == len(self.known) or self.known[at] != (x.t, i):
                    self.known.insert(at, (x.t, i))
        return self.pages[below]

    def last_id(self) -> int:
        if self._last is None:
            rows = self.archive.get("/products/%s-USD/trades?limit=1" % self.coin)
            self._last = int(rows[0]["trade_id"]) if rows else 0
        return self._last

    def _page_at(self, t: float) -> List[Tuple[int, Trade]]:
        """The page that holds the last trade at or before `t`. Empty if there is none."""
        low, high = (float(FIRST_DAY - 5000 * DAY), 0), (None, self.last_id() + 1)      # trade ids: everything up to low is before t
        turn = 0
        while high[1] - low[1] > 1:
            at = bisect_right(self.known, (t, 1 << 62))
            if at and self.known[at - 1][1] > low[1]:
                low = self.known[at - 1]
            if at < len(self.known) and self.known[at][1] < high[1]:
                high = self.known[at]
            span = high[1] - low[1]
            if span <= PAGE:
                below = high[1]
            else:
                share = 0.5 if turn % 3 == 2 or high[0] is None or low[1] == 0 else (t - low[0]) / max(high[0] - low[0], 1e-9)
                below = min(high[1], low[1] + 1 + max(PAGE // 2, min(span - 1, int(share * span) + PAGE // 2)))
            turn += 1
            page = self._page(below)
            if not page:
                return []
            if page[0][1].t <= t < page[-1][1].t or page[-1][1].t <= t and below >= high[1]:
                return page
            if page[-1][1].t <= t:
                low = max(low, (page[-1][1].t, below - 1), key=lambda x: x[1])
            else:
                high = min(high, (page[0][1].t, page[0][0]), key=lambda x: x[1])
        return self._page(high[1])

    def _timed(self, a: int, b: int) -> Dict[int, Trade]:
        """Trades from `a` to `b` from the second address, which can be asked by time. The newest 1,000 come first."""
        found: Dict[int, Trade] = {}
        while True:
            path = "%s/products/%s-USD/ticker?limit=%d&start=%d&end=%d" % (OTHER, self.coin, PAGE, a, b)
            lowest = min(found) + 50 if found else 0            # trades at the very same moment may be cut off in any order
            if lowest and not self.archive.has(path) and (self.archive.has(self._page_path(lowest)) or self.archive.free() == BASE):
                page = self._page(lowest)                       # the first address continues from a known trade
                found.update((i, x) for i, x in page if x.t >= a)
                if len(page) < PAGE or page[0][1].t < a:
                    return found
                b = int(min(x.t for _, x in page)) + 1
                continue
            rows = self.archive.get(path)["trades"]
            new = {int(r["trade_id"]): Trade(when(r["time"]), float(r["price"]), float(r["size"]), TAKER_BUYS[r["side"]]) for r in rows}
            more = len(new.keys() - found.keys())
            found.update(new)
            if len(rows) < PAGE:
                return found
            first = int(min(x.t for x in new.values())) + 1
            if not more or first >= b:
                raise Unavailable("%s: more trades in a second than one answer holds" % self.coin)
            b = first

    def _quick(self, a: float, b: float) -> Optional[List[Trade]]:
        """The same as `trades`, with fewer questions. None if the second address does not know this coin or has a hole here."""
        if self.coin + "-USD" not in self.archive.traded:
            return None
        try:
            found = self._timed(int(a) - 600, int(b) + 1)
            for back in (6 * HOUR, 10 * DAY):
                if any(x.t < a for x in found.values()):
                    break
                found.update(self._timed_last(int(a) - back, int(a) + 1))
        except (Unavailable, KeyError, TypeError, ValueError):
            return None
        rows = [found[i] for i in sorted(found) if found[i].t <= b]
        if not rows or not rows[0].t < a or any(p.t > q.t + 0.001 for p, q in zip(rows, rows[1:])):
            return None
        rows.sort(key=lambda x: x.t)                           # some times are a millionth of a second apart in the two addresses
        whole = range(int(a // MINUTE + 1) * MINUTE, int(b // MINUTE) * MINUTE, MINUTE)
        if whole:                                              # do the candles know about more trading than this?
            candles = sum(x.volume for x in (self.bar(MINUTE, m) for m in whole) if x)
            if abs(sum(x.size for x in rows if whole[0] <= x.t < whole[-1] + MINUTE) - candles) > 0.05 * candles:
                return None
        return rows[max(0, bisect_left([x.t for x in rows], a) - 1):]

    def _timed_last(self, a: int, b: int) -> Dict[int, Trade]:
        rows = self.archive.get("%s/products/%s-USD/ticker?limit=1&start=%d&end=%d" % (OTHER, self.coin, a, b))["trades"]
        return {int(r["trade_id"]): Trade(when(r["time"]), float(r["price"]), float(r["size"]), TAKER_BUYS[r["side"]]) for r in rows}

    def trades(self, a: float, b: float) -> List[Trade]:
        """All trades from `a` to `b`, after the last one before `a`."""
        b = min(b, self.end - 2)                               # the answers are asked for in whole seconds
        quick = self._quick(a, b)
        return self._slow(a, b) if quick is None else quick

    def _slow(self, a: float, b: float) -> List[Trade]:
        page = self._page_at(b)
        found = [x for x in page if x[1].t <= b]
        while page and page[0][1].t >= a and page[0][0] > 1:
            page = self._page(page[0][0])
            found = page + found
        rows = [x for _, x in found]
        first = max(0, bisect_left([x.t for x in rows], a) - 1)
        return rows[first:]
