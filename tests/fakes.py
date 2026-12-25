"""A stand-in for Coinbase's public REST API. Same fields as the real one, made-up round values."""
import urllib.parse

from cryptonian.bars import HOUR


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

    def __call__(self, url):
        self.calls.append(url)
        if self.fail:
            raise self.fail.pop(0)
        parts = urllib.parse.urlparse(url)
        q = dict(urllib.parse.parse_qsl(parts.query))
        server = self.now + self.server_offset
        if parts.path.endswith("/candles"):
            assert (int(q["end"]) - int(q["start"])) / HOUR < 350, "Coinbase refuses 350 or more"
            first = -(-int(q["start"]) // HOUR) * HOUR
            rows = [{"start": str(t), "open": "100", "high": "101", "low": "99", "close": "100.5", "volume": "7"}
                    for t in range(first, int(q["end"]) + 1, HOUR) if t <= self.now and t not in self.missing]
            return {"candles": rows[::-1]}, server
        if parts.path.endswith("/product_book"):
            return {"pricebook": {"product_id": q["product_id"], "time": "1970-01-12T13:46:40Z",
                                  "bids": [{"price": "99995", "size": "3"}, {"price": "99800", "size": "50"}],
                                  "asks": [{"price": "100005", "size": "4"}, {"price": "100300", "size": "60"}]}}, server
        if parts.path.endswith("/products"):
            wanted = [v for k, v in urllib.parse.parse_qsl(parts.query) if k == "product_ids"]
            return {"products": [self.products[w] for w in wanted if w in self.products]}, server
        return self.products[parts.path.rsplit("/", 1)[1]], server
