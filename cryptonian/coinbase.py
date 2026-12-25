"""Read-only adapter for Coinbase's public market data. No key, no account, no orders.

Everything specific to Coinbase's API stays in this file.
"""
from __future__ import annotations

import datetime as dt
import email.utils
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Tuple

from .bars import HOUR, Bar

BASE = "https://api.coinbase.com/api/v3/brokerage/market"
MAX_CANDLES = 300  # Coinbase refuses 350 or more
ATTEMPTS = 5


class DataError(Exception):
    """The exchange gave no usable answer."""


class Snapshot(NamedTuple):
    product_id: str
    ts: int                      # our clock, UTC
    server_time: Optional[int]   # exchange clock, UTC
    last: float
    index_price: Optional[float]
    settlement_price: Optional[float]
    bid: Optional[float]
    ask: Optional[float]
    spread_bps: Optional[float]
    bid_depth_25bps: float       # contracts resting within 25 bps of the middle
    ask_depth_25bps: float
    open_interest: Optional[float]
    volume_24h: Optional[float]
    funding_rate: Optional[float]
    funding_time: Optional[int]
    intraday_long: Optional[float]
    intraday_short: Optional[float]
    overnight_long: Optional[float]
    overnight_short: Optional[float]
    session_open: Optional[int]


Transport = Callable[[str], Tuple[Any, Optional[int]]]


def http_get(url: str) -> Tuple[Any, Optional[int]]:
    """Return the decoded JSON and the server's clock."""
    req = urllib.request.Request(url, headers={"User-Agent": "research-client", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=20) as r:
        date = r.headers.get("Date")
        server = int(email.utils.parsedate_to_datetime(date).timestamp()) if date else None
        return json.load(r), server


class CoinbasePublic:
    def __init__(self, transport: Transport = http_get, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep):
        self._transport, self._clock, self._sleep = transport, clock, sleep

    def _get(self, path: str, **params: Any) -> Tuple[Any, Optional[int]]:
        url = BASE + path + ("?" + urllib.parse.urlencode(params) if params else "")
        for attempt in range(ATTEMPTS):
            try:
                return self._transport(url)
            except urllib.error.HTTPError as e:
                if e.code != 429 and e.code < 500:
                    raise DataError("%s refused with HTTP %d" % (path, e.code)) from e
                error: Exception = e
            except (OSError, ValueError) as e:  # network failure or a broken reply
                error = e
            if attempt < ATTEMPTS - 1:
                self._sleep(2 ** attempt)
        raise DataError("%s failed %d times: %s" % (path, ATTEMPTS, error)) from error

    def candles(self, product_id: str, start: int, end: int) -> List[Bar]:
        """Closed hourly candles that start in [start, end), oldest first."""
        now = int(self._clock())
        found: Dict[int, Bar] = {}
        t = start
        while t < end:
            stop = min(t + MAX_CANDLES * HOUR, end)
            reply, _ = self._get("/products/%s/candles" % product_id, granularity="ONE_HOUR", start=t, end=stop - 1)
            try:
                bars = [Bar(int(c["start"]), *(float(c[k]) for k in ("open", "high", "low", "close", "volume")))
                        for c in reply["candles"]]
            except (KeyError, TypeError, ValueError) as e:
                raise DataError("unexpected candles for %s: %r" % (product_id, e)) from e
            for b in bars:
                if start <= b.start < end and b.start + HOUR <= now:
                    found[b.start] = b
            t = stop
            if t < end:
                self._sleep(0.12)
        return [found[k] for k in sorted(found)]

    def snapshot(self, product_id: str) -> Snapshot:
        return self.product(product_id)[0]

    def product(self, product_id: str) -> Tuple[Snapshot, Dict[str, Any]]:
        """Live market state, plus the contract terms for health.check_contract."""
        p, server = self._get("/products/" + product_id)
        seen = int(self._clock())
        book_reply, _ = self._get("/product_book", product_id=product_id, limit=100)
        try:
            d = p["future_product_details"]
            book = book_reply["pricebook"]
            bids = [(float(x["price"]), float(x["size"])) for x in book["bids"]]
            asks = [(float(x["price"]), float(x["size"])) for x in book["asks"]]
            bid = max((x[0] for x in bids), default=None)
            ask = min((x[0] for x in asks), default=None)
            mid = (bid + ask) / 2 if bid and ask else None
            intraday, overnight = d.get("intraday_margin_rate") or {}, d.get("overnight_margin_rate") or {}
            session = (p.get("fcm_trading_session_details") or {}).get("is_session_open")
            snap = Snapshot(
                product_id=product_id, ts=seen, server_time=server, last=float(p["price"]),
                index_price=_num(d.get("index_price")), settlement_price=_num(d.get("settlement_price")),
                bid=bid, ask=ask, spread_bps=(ask - bid) / mid * 10_000 if mid else None,
                bid_depth_25bps=sum(s for x, s in bids if mid and x >= mid * 0.9975),
                ask_depth_25bps=sum(s for x, s in asks if mid and x <= mid * 1.0025),
                open_interest=_num(d.get("open_interest")), volume_24h=_num(p.get("volume_24h")),
                funding_rate=_num(d.get("funding_rate")), funding_time=_time(d.get("funding_time")),
                intraday_long=_num(intraday.get("long_margin_rate")),
                intraday_short=_num(intraday.get("short_margin_rate")),
                overnight_long=_num(overnight.get("long_margin_rate")),
                overnight_short=_num(overnight.get("short_margin_rate")),
                session_open=None if session is None else int(session))
            terms = {"product_id": p["product_id"], "underlying": d["contract_root_unit"],
                     "size": float(d["contract_size"]), "tick": float(p["price_increment"]),
                     "currency": p["quote_currency_id"],
                     "tradable": not any(p.get(k) for k in ("is_disabled", "trading_disabled", "cancel_only", "view_only"))}
        except (KeyError, TypeError, ValueError) as e:
            raise DataError("unexpected reply for %s: %r" % (product_id, e)) from e
        return snap, terms


def _num(x: Any) -> Optional[float]:
    return float(x) if x not in (None, "") else None


def _time(x: Any) -> Optional[int]:
    if not x:
        return None
    return int(dt.datetime.fromisoformat(x.replace("Z", "+00:00")).timestamp())
