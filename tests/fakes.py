"""A stand-in for Coinbase's public REST API. Same fields as the real one, made-up round values."""
import urllib.parse

from cryptonian.bars import DAY, HOUR


def product(pid="BIP-20DEC30-CDE", price="100000", size="0.01", tick="5", funding="0.00001",
            funding_time="1970-01-12T13:00:00Z", oi="1000", root="BTC"):
    return {
        "product_id": pid, "price": price, "volume_24h": "5000", "mid_market_price": price,
        "price_increment": tick, "is_disabled": False, "cancel_only": False, "trading_disabled": False,
        "view_only": False, "quote_currency_id": "USD", "product_type": "FUTURE",
        "fcm_trading_session_details": {"is_session_open": True, "session_state": "FCM_TRADING_SESSION_STATE_OPEN"},
        "future_product_details": {
            "venue": "cde", "contract_size": size, "contract_root_unit": root,
            "contract_expiry": "2089-12-30T16:00:00Z", "open_interest": oi, "funding_rate": funding,
            "funding_time": funding_time, "index_price": "99990", "settlement_price": "99000",
            "intraday_margin_rate": {"long_margin_rate": "0.1", "short_margin_rate": "0.1"},
            "overnight_margin_rate": {"long_margin_rate": "0.2", "short_margin_rate": "0.25"},
        },
    }


class FakeCoinbase:
    """Answers GET requests from memory. `fail` holds exceptions to raise first, one per call."""

    def __init__(self, now=1_000_000, server_offset=0):
        self.now, self.server_offset = now, server_offset
        self.calls, self.fail = [], []
        self.products = {"BIP-20DEC30-CDE": product(),
                         "ETP-20DEC30-CDE": product("ETP-20DEC30-CDE", "2000", "0.1", "0.5", root="ETH")}
        self.missing = set()
        self.wrong, self.day_volume = {}, 24 * 7.0             # hours with the candle of a whole week: {start: volume}
        self.spot, self.bars, self.books, self.notices, self.ideas = [], {}, {}, [], None

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise self.fail.pop(0)
        parts = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        server = self.now + self.server_offset
        if parts.netloc == "status.exchange.coinbase.com":
            return {"incidents": self.notices}, server
        if parts.netloc == "raw.githubusercontent.com":
            if self.ideas is None:
                raise OSError("no such page")
            return self.ideas, server
        if q.get("granularity") == "ONE_MINUTE":
            return {"candles": [dict(zip(("start", "low", "high", "open", "close", "volume"), map(str, b))) for b in self.bars.get(parts.path.split("/")[-2], ())
                                if int(q["start"]) <= b[0] <= int(q["end"])][::-1]}, server
        if q.get("granularity") == "ONE_DAY":
            days = range(-(-int(q["start"]) // DAY) * DAY, int(q["end"]) + 1, DAY)
            return {"candles": [{"start": str(t), "open": "100", "high": "101", "low": "99", "close": "100.5", "volume": str(self.day_volume)} for t in days if self.day_volume]}, server
        if parts.path.endswith("/candles"):
            assert (int(q["end"]) - int(q["start"])) / HOUR < 350, "Coinbase refuses 350 or more"
            first = -(-int(q["start"]) // HOUR) * HOUR
            rows = [{"start": str(t), "open": "100", "high": "101", "low": "99", "close": "100.5", "volume": str(self.wrong.get(t, 7))}
                    for t in range(first, int(q["end"]) + 1, HOUR) if t <= self.now and t not in self.missing]
            return {"candles": rows[::-1]}, server
        if parts.path.endswith("/product_book") and q["product_id"] in self.books:
            return {"pricebook": {side: [{"price": str(p), "size": str(n)} for p, n in rows] for side, rows in self.books[q["product_id"]].items()}}, server
        if parts.path.endswith("/product_book"):
            return {"pricebook": {"product_id": q["product_id"], "time": "1970-01-12T13:46:40Z",
                                  "bids": [{"price": "99995", "size": "3"}, {"price": "99800", "size": "50"}],
                                  "asks": [{"price": "100005", "size": "4"}, {"price": "100300", "size": "60"}]}}, server
        if parts.path.endswith("/products"):
            if q.get("product_type") == "SPOT":
                return {"products": self.spot}, server
            wanted = [v for k, v in urllib.parse.parse_qsl(parts.query) if k == "product_ids"]
            return {"products": [self.products[w] for w in wanted if w in self.products]}, server
        return self.products[parts.path.rsplit("/", 1)[1]], server


def suspension(names, day="7 January 2027", **kw):
    """In Coinbase's own words, with other coins."""
    return dict({"name": "Upcoming Trading Suspension: " + names, "status": "monitoring", "shortlink": "https://stspg.io/x", "incident_updates": [{"body":
                "We regularly monitor the assets on our exchange to ensure they meet our listing standards. Based on recent reviews, we will suspend trading for Coin One (ONE) & Coin.Two (TWO) "
                "on %s on or around 2 PM ET.\n\nWhat does this mean for you?" % day}]}, **kw)


def spot_product(coin="PEPE", price="100", usd="5000000", **kw):
    return dict({"product_id": coin + "-USD", "base_currency_id": coin, "quote_currency_id": "USD", "base_name": coin.title(), "price": price, "status": "online",
                 "price_percentage_change_24h": "2", "approximate_quote_24h_volume": usd, "new_at": "1970-01-02T00:00:00.123456789Z", "view_only": False, "limit_only": False}, **kw)
