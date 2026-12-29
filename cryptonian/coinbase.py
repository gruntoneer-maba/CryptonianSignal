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
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Tuple, Union

from .bars import DAY, HOUR, Bar

BASE = "https://api.coinbase.com/api/v3/brokerage/market"
NOTICES = "https://status.exchange.coinbase.com/api/v2/incidents.json"      # Coinbase announces here when it will stop trading a coin
TIME = "https://api.coinbase.com/api/v3/brokerage/time"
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


def server_clock(date: Optional[str]) -> Optional[int]:
    return int(email.utils.parsedate_to_datetime(date).timestamp()) if date else None


def seconds(time: str) -> float:
    """Coinbase's UTC times, which may have nine digits after the point."""
    whole = dt.datetime.strptime(time[:19] + "+0000", "%Y-%m-%dT%H:%M:%S%z").timestamp()
    return whole + float("0" + (time[19:].rstrip("Z") or ".0"))


def http_get(url: str) -> Tuple[Any, Optional[int]]:
    """Return the decoded JSON and the server's clock."""
    req = urllib.request.Request(url, headers={"User-Agent": "research-client", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r), server_clock(r.headers.get("Date"))


class CoinbasePublic:
    def __init__(self, transport: Transport = http_get, clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, attempts: int = ATTEMPTS):
        self._transport, self._clock, self._sleep, self._attempts = transport, clock, sleep, attempts

    def _get(self, path: str, **params: Any) -> Tuple[Any, Optional[int]]:
        url = (path if path.startswith("https:") else BASE + path) + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
        for attempt in range(self._attempts):
            try:
                return self._transport(url)
            except urllib.error.HTTPError as e:
                if e.code != 429 and e.code < 500:
                    raise DataError("%s refused with HTTP %d" % (path, e.code)) from e
                error: Exception = e
            except (OSError, ValueError) as e:  # network failure or a broken reply
                error = e
            if attempt < self._attempts - 1:
                self._sleep(2 ** attempt)
        raise DataError("%s failed %d times: %s" % (path, self._attempts, error)) from error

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
        for t in [t for t in found if self._too_large(found, t) and t + DAY <= now]:
            if self._day_volume(product_id, t) * 1.02 < found[t].volume:
                del found[t]
        return [found[k] for k in sorted(found)]

    @staticmethod
    def _too_large(found: Dict[int, Bar], t: int) -> bool:
        """Where the first hour of a week or month has no trades, Coinbase can answer with the candle of that whole week or month, so
        with prices from the future. Could this be one? It holds more than the rest of its day."""
        if t % DAY or (t // DAY + 3) % 7 and time.gmtime(t).tm_mday != 1:
            return False
        return found[t].volume > sum(found[k].volume for k in range(t + HOUR, t + DAY, HOUR) if k in found)

    def _day_volume(self, product_id: str, day: int) -> float:
        reply, _ = self._get("/products/%s/candles" % product_id, granularity="ONE_DAY", start=day, end=day + DAY - 1)
        try:
            return sum(float(c["volume"]) for c in reply["candles"] if int(c["start"]) == day)
        except (KeyError, TypeError, ValueError) as e:
            raise DataError("unexpected candles for %s: %r" % (product_id, e)) from e

    def minutes(self, product_id: str, start: int, end: int) -> List[Bar]:
        """One-minute candles, oldest first. The last one may still be growing."""
        reply, _ = self._get("/products/%s/candles" % product_id, granularity="ONE_MINUTE", start=start, end=end)
        try:
            return sorted(Bar(int(c["start"]), *(float(c[k]) for k in ("open", "high", "low", "close", "volume"))) for c in reply["candles"])
        except (KeyError, TypeError, ValueError) as e:
            raise DataError("unexpected candles for %s: %r" % (product_id, e)) from e

    def time(self) -> float:
        """Coinbase's own clock."""
        reply, _ = self._get(TIME)
        try:
            return int(reply["epochMillis"]) / 1000
        except (KeyError, TypeError, ValueError) as e:
            raise DataError("unexpected time: %r" % e) from e

    def book(self, product_id: str) -> Tuple[List[Tuple[float, float]], List[Tuple[float, float]]]:
        """The best 50 orders on each side, as (price, size)."""
        reply, _ = self._get("/product_book", product_id=product_id, limit=50)
        try:
            bids, asks = ([(float(x["price"]), float(x["size"])) for x in reply["pricebook"][side]] for side in ("bids", "asks"))
        except (KeyError, TypeError, ValueError) as e:
            raise DataError("unexpected order book for %s: %r" % (product_id, e)) from e
        return bids, asks

    def spot(self) -> List[Dict[str, Any]]:
        """Every spot product, as Coinbase describes it."""
        reply, _ = self._get("/products", product_type="SPOT")
        if not isinstance(reply, dict) or not reply.get("products"):
            raise DataError("no spot products")
        return reply["products"]

    def notices(self) -> List[Dict[str, Any]]:
        """The newest 50 notices on the status page of Coinbase's exchange."""
        reply, _ = self._get(NOTICES)
        if not isinstance(reply, dict) or not isinstance(reply.get("incidents"), list):
            raise DataError("no notices")
        return reply["incidents"]

    def page(self, url: str) -> Any:
        """Any other public page that answers with JSON."""
        return self._get(url)[0]

    def price(self, product_id: str) -> float:
        """Last price of any public product, spot included."""
        reply, _ = self._get("/products/" + product_id)
        try:
            price = float(reply["price"])
        except (KeyError, TypeError, ValueError) as e:
            raise DataError("no price for %s: %r" % (product_id, e)) from e
        if not 0 < price < float("inf"):
            raise DataError("no price for %s" % product_id)
        return price

    def snapshot(self, product_id: str) -> Snapshot:
        return self.product(product_id)[0]

    def product(self, product_id: str) -> Tuple[Snapshot, Dict[str, Any]]:
        """Live market state, plus the contract terms for health.check_contract."""
        p, server = self._get("/products/" + product_id)
        seen = int(self._clock())
        return self._read(product_id, p, seen, server)

    def live(self, product_ids: Sequence[str]) -> Dict[str, Union[Tuple[Snapshot, Dict[str, Any]], DataError]]:
        """The same as `product` for many contracts, with far fewer requests. A bad one yields its error.

        After three bad ones in a row the rest are skipped, because the network is probably gone.
        """
        reply, server = self._get("/products", product_ids=list(product_ids))
        seen = int(self._clock())
        try:
            listed = {p["product_id"]: p for p in reply["products"]}
        except (KeyError, TypeError) as e:
            raise DataError("unexpected product list: %r" % e) from e
        found: Dict[str, Union[Tuple[Snapshot, Dict[str, Any]], DataError]] = {}
        failures = 0
        for i in product_ids:
            try:
                if failures >= 3:
                    raise DataError("skipped after repeated failures")
                if i not in listed:
                    raise DataError("%s is missing from the product list" % i)
                found[i] = self._read(i, listed[i], seen, server)
                failures = 0
            except DataError as e:
                found[i] = e
                failures += 1
        return found

    def _read(self, product_id: str, p: Any, seen: int, server: Optional[int]) -> Tuple[Snapshot, Dict[str, Any]]:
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
