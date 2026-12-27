"""A stand-in for Coinbase's private account addresses. Field names follow Coinbase's documentation, all values are made up."""
import gzip
import io
import json
import urllib.error
import urllib.parse

import pytest

from cryptonian import account as own
from cryptonian import desk as d
from cryptonian import spot, watch
from cryptonian.account import Fill, trades
from cryptonian.bars import DAY, HOUR
from cryptonian.contracts import CONTRACTS
from cryptonian.desk import Desk
from cryptonian.store import Store
from tests.test_app import NOW, filled, phone, quote  # noqa: F401

BTC, ETH = CONTRACTS["BTC"].product_id, CONTRACTS["ETH"].product_id
usd = lambda x: {"value": str(x), "currency": "USD"}


def http(code):
    return urllib.error.HTTPError("https://x", code, "x", {}, io.BytesIO())      # Python 3.9 needs a body


class Bank:
    def __init__(self):
        self.rights = {"can_view": True, "can_trade": False, "can_transfer": False, "portfolio_type": "DEFAULT"}
        self.accounts = [{"currency": "EUR", "platform": "ACCOUNT_PLATFORM_CONSUMER", "available_balance": {"value": "120", "currency": "EUR"}, "hold": {"value": "5", "currency": "EUR"}},
                         {"currency": "USDC", "available_balance": {"value": "10", "currency": "USDC"}},
                         {"currency": "BTC", "available_balance": {"value": "0.5", "currency": "BTC"}},
                         {"currency": "USD", "platform": "ACCOUNT_PLATFORM_CFM_CONSUMER", "available_balance": usd(90)}]
        self.balance = {"cfm_usd_balance": usd(90), "unrealized_pnl": usd(-2.5), "initial_margin": usd(20), "available_margin": usd(70), "liquidation_buffer_amount": usd(60)}
        self.prices = {"BTC-USD": "50000", "BTC-EUR": "39000"}
        self.held, self.rows, self.fail, self.calls, self.proof_before = [], [], {}, [], None

    def trade(self, product, ts, side, size, price, fee=0.1, order=None, **kw):
        i = len(self.rows)
        self.rows.append(dict({"entry_id": "e%03d" % i, "order_id": order or "o%d" % i, "product_id": product, "trade_time": own._iso(ts)[:-1] + ".123456Z", "side": side,
                               "size": str(size), "price": str(price), "commission": str(fee), "trade_type": "FILL", "size_in_quote": False}, **kw))

    def hold(self, product, side, n, entry=100.0):
        self.held = [{"product_id": product, "side": side, "number_of_contracts": str(n), "avg_entry_price": str(entry), "current_price": "101", "unrealized_pnl": "1"}]

    def __call__(self, url, token):
        assert token == "signed:" + urllib.parse.urlsplit(url).path.split("/brokerage/")[1] and url.startswith("https://api.coinbase.com/")
        path, q = token[7:], dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        self.calls.append(path)
        if path in self.fail:
            raise self.fail[path]
        if path == "key_permissions":
            return self.rights
        if path == "accounts":
            return {"accounts": self.accounts[2:] if q.get("cursor") else self.accounts[:2], "has_next": not q.get("cursor"), "cursor": "" if q.get("cursor") else "2"}
        if path == "cfm/balance_summary":
            return {"balance_summary": self.balance}
        if path == "cfm/positions":
            return {"positions": self.held}
        if path == "transaction_summary":
            return {"fee_tier": {"taker_fee_rate": "0.006", "maker_fee_rate": "0.004"}}
        if path == "products":
            pairs = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query).get("product_ids")
            if pairs:
                return {"products": [{"product_id": k, "price": v} for k, v in self.prices.items() if k in pairs]}
            assert q == {"product_type": "SPOT", "get_tradability_status": "true"}
            return {"products": [{"base_currency_id": c, "quote_currency_id": q, "view_only": v} for c, q, v in (
                ("PEPE", "USD", True), ("PEPE", "USDC", False), ("DOGE", "USD", True), ("DOGE", "USDC", True), ("SOL", "GBP", False), ("SOL", "EUR", False), ("SOL", "USDC", False))]}
        assert q["product_types"] == "FUTURE"
        since = own.seconds(q["start_sequence_timestamp"])
        if self.proof_before and since < self.proof_before:
            return {"fills": [], "cursor": "", "proof_token_required": True}
        rows = [r for r in self.rows if own.seconds(r["trade_time"]) >= since][::-1]
        at = int(q.get("cursor") or 0)
        return {"fills": rows[at:at + 2], "cursor": str(at + 2) if at + 2 < len(rows) else ""}


class Key:
    def token(self, path):
        return "signed:" + path


@pytest.fixture
def bank():
    return Bank()


@pytest.fixture
def stores(filled):  # noqa: F811
    return Store(filled.paths[0]), Desk(filled.paths[1])


def update(stores, bank, now=NOW):
    return own.update(*stores, Key().token, now, bank)


# The key -------------------------------------------------------------------------------------------
@pytest.mark.parametrize("rights,code", [
    ({"can_trade": True}, "KEY_CAN_TRADE"), ({"can_transfer": True}, "KEY_CAN_TRADE"), ({"can_trade": None}, "KEY_RIGHTS_UNKNOWN"),
    ({"can_transfer": "false"}, "KEY_RIGHTS_UNKNOWN"), ({"can_view": False}, "KEY_CANNOT_VIEW")])
def test_a_key_that_can_do_more_than_look_is_refused_before_anything_is_read(stores, bank, rights, code):
    bank.rights.update(rights)
    assert update(stores, bank) == code and bank.calls == ["key_permissions"]
    assert stores[1].get("account")["problem"] == code and "cash" not in stores[1].get("account")


def test_a_key_that_says_nothing_about_trading_is_refused(stores, bank):
    bank.rights = {"can_view": True}
    assert update(stores, bank) == "KEY_RIGHTS_UNKNOWN"


def test_the_first_use_of_a_bad_key_leaves_nothing_behind(filled, bank, monkeypatch):  # noqa: F811
    monkeypatch.setattr(own.Reader, "get", lambda self, path, **q: {"can_view": True, "can_trade": True, "can_transfer": False})
    assert own.connect(*filled.paths, Key()) == "KEY_CAN_TRADE"
    assert filled("own_account") == {"known": None}


def test_only_seven_addresses_can_be_read_and_nothing_is_ever_sent(bank):
    for path in ("orders", "orders/batch_cancel", "portfolios/move_funds", "cfm/sweeps/schedule"):
        with pytest.raises(ValueError):
            own.Reader(Key().token, bank).get(path)
    assert bank.calls == []


def test_the_request_is_a_get_and_a_redirect_is_not_followed(monkeypatch):
    seen = []

    class Reply:
        __enter__ = lambda self: self
        __exit__ = lambda self, *a: None
        read = lambda self, *a: gzip.compress(b"{}")
        headers = {"Content-Encoding": "gzip"}
    monkeypatch.setattr(own, "_open", lambda request, timeout: seen.append(request) or Reply())
    assert own.send(own.BASE + "accounts", "t") == {}
    assert seen[0].get_method() == "GET" and seen[0].data is None and seen[0].get_header("Authorization") == "Bearer t"
    assert own._NoDetours().redirect_request(None, None, 302, "", {}, "https://elsewhere") is None


# Balances ------------------------------------------------------------------------------------------
def test_cash_and_futures_are_added_in_euros_and_coins_are_not(stores, bank, filled):  # noqa: F811
    assert update(stores, bank) == ""
    r = filled("own_account")
    assert r["known"]["cash"] == [["EUR", 125.0], ["USDC", 10.0]] and r["known"]["futures"]["cash"] == 90.0 and r["known"]["missing"] == {}
    assert r["equity_eur"] == pytest.approx(125 + (10 + 90 - 2.5) / 1.25)       # the futures wallet is not counted twice


def coin(name, amount, hold=0):
    return {"currency": name, "platform": "ACCOUNT_PLATFORM_CONSUMER", "available_balance": {"value": str(amount), "currency": name}, "hold": {"value": str(hold), "currency": name}}


def test_spot_coins_are_shown_at_the_last_price_and_added_up(stores, bank, filled):  # noqa: F811
    bank.accounts += [coin("SOL", 2, hold=1), coin("ONLYEUR", 10), coin("SHIB", "0")]
    bank.prices.update({"SOL-USD": "100", "ONLYEUR-EUR": "3", "ONLYEUR-GBP": "9"})
    assert update(stores, bank) == ""
    s = filled("own_account")["spot"]
    assert [(c["coin"], c["amount"], c["price"], c["currency"]) for c in s["coins"]] == [("BTC", 0.5, 50000.0, "USD"), ("SOL", 3.0, 100.0, "USD"), ("ONLYEUR", 10.0, 3.0, "EUR")]
    assert [c["value"] for c in s["coins"]] == pytest.approx([20000, 240, 30])
    assert s["whole"] and s["total"] == pytest.approx(20270 + 125 + 10 / 1.25)
    r = filled("own_account")
    assert r["equity_eur"] == pytest.approx(203) and r["total_eur"] == pytest.approx(203 + 20270)
    assert r["size_eur"] is None                               # the cash alone would be far too low a size for this account


def test_the_cash_is_suggested_as_the_account_size_only_without_real_money_in_coins(stores, bank, filled):  # noqa: F811
    bank.accounts[2] = coin("BTC", 0.0001)
    assert update(stores, bank) == "" and filled("own_account")["size_eur"] == pytest.approx(203)
    bank.accounts.append(coin("ODD", 5))                       # of unknown value
    assert update(stores, bank) == "" and filled("own_account")["size_eur"] is None


def test_a_coin_without_a_price_is_listed_but_not_guessed(stores, bank, filled):  # noqa: F811
    bank.accounts += [coin("ODD", 7), coin("EMPTY", 1)]
    bank.prices["EMPTY-USD"] = ""
    assert update(stores, bank) == ""
    s = filled("own_account")["spot"]
    assert [(c["coin"], c["value"]) for c in s["coins"]] == [("BTC", pytest.approx(20000)), ("EMPTY", None), ("ODD", None)]
    assert not s["whole"] and s["total"] == pytest.approx(20000 + 133)


def test_without_prices_the_coins_still_appear_and_without_the_account_nothing_does(stores, bank, filled):  # noqa: F811
    bank.fail = {"products": http(403)}
    assert update(stores, bank) == ""
    r = filled("own_account")
    assert r["known"]["missing"]["prices"] == "ACCOUNT_NOT_SHOWN_403" and r["spot"]["coins"][0]["amount"] == 0.5 and not r["spot"]["whole"]
    bank.fail = {"accounts": http(403)}
    assert update(stores, bank) == ""
    r = filled("own_account")
    assert r["known"]["missing"]["cash"] == "ACCOUNT_NOT_SHOWN_403" and r["spot"] is None and "prices" not in r["known"]["missing"]


def test_many_coins_are_priced_in_several_requests(stores, bank, filled):  # noqa: F811
    bank.accounts += [coin("C%d" % i, 1) for i in range(120)]
    bank.prices.update({"C%d-USD" % i: "1.25" for i in range(120)})
    assert update(stores, bank) == ""
    s = filled("own_account")["spot"]
    assert s["whole"] and len(s["coins"]) == 121 and s["total"] == pytest.approx(20000 + 133 + 120)


def test_an_account_read_by_an_older_version_has_no_coins_yet(stores, bank, filled):  # noqa: F811
    assert update(stores, bank) == ""
    old = stores[1].get("account")
    del old["coins"]
    stores[1].put("account", old)
    assert filled("own_account")["spot"] is None


def test_what_coinbase_does_not_show_is_reported_and_the_rest_still_arrives(stores, bank, filled):  # noqa: F811
    bank.fail = {"cfm/balance_summary": http(403), "cfm/positions": http(404)}
    bank.trade(ETH, NOW - HOUR, "BUY", 1, 2000)
    assert update(stores, bank) == ""
    r = filled("own_account")
    assert r["known"]["missing"] == {"futures": "ACCOUNT_NOT_SHOWN_403", "positions": "ACCOUNT_NOT_SHOWN_404"}
    assert r["known"]["futures"] is None and r["equity_eur"] is None and r["from_coinbase"] == 1


@pytest.mark.parametrize("error,code", [(http(401), "ACCOUNT_KEY_REFUSED"), (http(503), "ACCOUNT_BUSY"), (http(429), "ACCOUNT_BUSY"), (OSError("down"), "ACCOUNT_NO_CONNECTION")])
def test_after_a_failure_the_last_good_reading_stays(stores, bank, error, code):
    update(stores, bank)
    bank.fail = {"accounts": error}
    assert update(stores, bank, NOW + HOUR) == code
    known = stores[1].get("account")
    assert known["problem"] == code and known["ts"] == NOW and known["tried"] == NOW + HOUR and known["cash"]
    bank.fail = {}
    assert update(stores, bank, NOW + 2 * HOUR) == "" and stores[1].get("account")["problem"] is None


def test_nonsense_from_coinbase_is_not_stored(stores, bank):
    bank.balance["cfm_usd_balance"] = {"value": "nan", "currency": "USD"}
    bank.held = [{"product_id": BTC, "side": "UNKNOWN", "number_of_contracts": "1"}]
    assert update(stores, bank) == ""
    assert stores[1].get("account")["missing"] == {"futures": "ACCOUNT_STRANGE_REPLY", "positions": "ACCOUNT_STRANGE_REPLY"}


# Fills to trades -----------------------------------------------------------------------------------
def fill(i, side, n, price, product=ETH, order=None, fee=0.2):
    return Fill("f%d" % i, order or "o%d" % i, product, 1000 * i, side, n, price, fee)


def test_a_trade_runs_from_the_first_contract_to_the_last():
    (t,), cut = trades([fill(1, 1, 2, 100.0), fill(2, 1, 2, 110.0), fill(3, -1, 1, 120.0), fill(4, -1, 3, 116.0)])
    assert (t["contracts"], t["entry"], t["exit"], t["opened"], t["closed"]) == (4, 105.0, 117.0, 1000, 4000)
    assert t["fees"] == pytest.approx(0.8) and not t["averaged"] and cut == []
    by_hand = 0.1 * (-2 * 100 - 2 * 110 + 120 + 3 * 116)
    assert CONTRACTS["ETH"].pnl(1, t["contracts"], t["entry"], t["exit"]) == pytest.approx(by_hand)


def test_a_sale_larger_than_the_position_ends_one_trade_and_starts_the_opposite_one():
    (a, b), _ = trades([fill(1, 1, 1, 100.0), fill(2, -1, 3, 90.0, fee=0.3), fill(3, 1, 1, 80.0)])
    assert (a["direction"], a["exit"], a["fees"]) == (1, 90.0, pytest.approx(0.3))
    assert (b["direction"], b["contracts"], b["entry"], b["closed"], b["key"]) == (-1, 1, 90.0, None, "f2+") and b["fees"] == pytest.approx(0.4)


def test_buying_more_at_a_worse_price_is_noticed_but_one_order_in_pieces_is_not():
    assert trades([fill(1, 1, 1, 100.0), fill(2, 1, 1, 95.0)])[0][0]["averaged"]
    assert not trades([fill(1, 1, 1, 100.0, order="a"), fill(2, 1, 1, 99.0, order="a")])[0][0]["averaged"]
    assert trades([fill(1, -1, 1, 100.0), fill(2, -1, 1, 105.0)])[0][0]["averaged"]


def test_a_trade_that_began_before_the_list_is_left_out_not_guessed():
    fills = [fill(1, -1, 2, 100.0), fill(2, 1, 1, 90.0), fill(3, -1, 1, 95.0)]
    found, cut = trades(fills, {})                # two were held before the first sale
    assert cut == ["ETH"] and [(t["direction"], t["opened"], t["exit"]) for t in found] == [(1, 2000, 95.0)]
    assert trades(fills, {ETH: -2})[1] == []


def test_corrections_and_other_products_are_counted_not_used(stores, bank):
    bank.trade("BTC-USD", NOW - 9, "BUY", 0.5, 1)
    bank.trade(ETH, NOW - 8, "BUY", 1, 2000, trade_type="CORRECTION")
    bank.trade(ETH, NOW - 7, "BUY", 1.5, 2000)
    update(stores, bank)
    update(stores, bank, NOW + HOUR)
    assert stores[1].get("account")["unused"] == 3 and stores[1].entries() == []


def test_older_trades_that_need_a_proof_are_reported_as_missing(stores, bank):
    bank.proof_before = NOW - 90 * DAY
    bank.trade(ETH, NOW - DAY, "BUY", 1, 2000)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank)
    assert stores[1].get("account")["older_hidden"] and len(stores[1].entries()) == 1
    bank.proof_before = NOW + 99 * DAY
    update(stores, bank, NOW + HOUR)
    known = stores[1].get("account")
    assert known["missing"] == {"trades": "ACCOUNT_WANTS_PROOF"} and len(stores[1].entries()) == 1


# Journal -------------------------------------------------------------------------------------------
def test_a_trade_is_followed_from_opening_to_result(stores, bank, filled):  # noqa: F811
    desk = stores[1]
    update(stores, bank, NOW - 5 * HOUR)
    bank.trade(ETH, NOW - 4 * HOUR, "BUY", 1, 2000, fee=0.16)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank, NOW - 3 * HOUR)
    (e,) = desk.entries()
    assert (e["money"], e["closed"], e["stop"], e["flags"], e["before"]) == ("real", None, None, ["NO_SIGNAL"], False)
    assert filled("today")["accounts"][1]["open"] == 1 and filled("today")["accounts"][1]["risk_eur"] == pytest.approx(200 / 1.25)      # no stop: all of it is at risk
    bank.trade(ETH, NOW - HOUR, "SELL", 1, 2050, fee=0.17)
    bank.held = []
    update(stores, bank)
    update(stores, bank, NOW + HOUR)
    (e,) = desk.entries()
    hours = 3
    paid = hours * 0.00002 * 200
    assert e["funding"] == pytest.approx(paid) and e["funding_source"] == "recorded"
    assert d.result_eur(e) == pytest.approx((5 - 0.33 - paid) / 1.25)
    mine = filled("performance")["mine"]["real"]
    assert mine["trades"] == 1 and mine["fees_eur"] == pytest.approx(0.33 / 1.25) and mine["mistakes"] == 1


def test_funding_is_marked_unknown_when_the_phone_did_not_record_it(stores, bank):
    bank.trade(ETH, NOW - 20 * DAY, "SELL", 1, 2000)
    bank.trade(ETH, NOW - 19 * DAY, "BUY", 1, 1900)
    update(stores, bank)
    (e,) = stores[1].entries()
    assert e["funding"] == 0.0 and e["funding_source"] == "none" and d.result_eur(e) == pytest.approx((10 - 0.2) / 1.25)


def test_trades_from_before_the_connection_count_in_the_results_but_never_trigger_a_loss_limit(stores, bank, filled):  # noqa: F811
    stores[1].change("equity_eur", 200.0, NOW)
    bank.trade(ETH, NOW - 3 * HOUR, "BUY", 5, 2000)
    bank.trade(ETH, NOW - 2 * HOUR, "SELL", 5, 1800)
    update(stores, bank)
    mine = filled("performance")["mine"]["real"]
    assert mine["result_eur"] < -70 and filled("today")["limits"] == []
    assert (mine["unchecked"], mine["unchecked_eur"], mine["followed_eur"], mine["mistakes"]) == (1, mine["result_eur"], 0.0, 0)      # nobody checked its rules
    bank.trade(ETH, NOW + HOUR, "BUY", 5, 2000)
    bank.trade(ETH, NOW + 2 * HOUR, "SELL", 5, 1800)
    update(stores, bank, NOW + 3 * HOUR)
    filled.clock = NOW + 3 * HOUR
    assert filled("today")["limits"][0]["money"] == "real"
    assert "OVER_LEVERAGE" in stores[1].entries()[1]["flags"] and "OVER_LEVERAGE" not in stores[1].entries()[0]["flags"]


def test_what_the_owner_wrote_by_hand_is_completed_not_doubled(stores, bank, filled):  # noqa: F811
    id = filled("journal_add", entry=dict(kind="taken", money="real", coin="ETH", direction=1, contracts=1, entry=2_001.0, stop=1_950.0, signal=None, emotion="fomo"))["id"]
    bank.trade(ETH, NOW - 60, "BUY", 1, 2000)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank)
    (e,) = stores[1].entries()
    assert (e["id"], e["entry"], e["stop"], e["emotion"]) == (id, 2000.0, 1950.0, "fomo") and e["coinbase"]


def test_a_deleted_trade_stays_deleted(stores, bank, filled):  # noqa: F811
    bank.trade(ETH, NOW - 60, "BUY", 1, 2000)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank)
    filled("journal_delete", id=stores[1].entries()[0]["id"])
    update(stores, bank, NOW + HOUR)
    assert stores[1].entries() == []


def test_the_stop_and_the_mood_can_be_added_later(stores, bank, filled):  # noqa: F811
    stores[1].change("equity_eur", 200.0, NOW)
    bank.trade(ETH, NOW - 60, "BUY", 1, 2000)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank)
    id = stores[1].entries()[0]["id"]
    assert filled("journal_stop", id=id, stop=2_100.0) == {"error": "BAD_STOP"}
    filled("journal_stop", id=id, stop=1_900.0)
    filled("journal_note", id=id, emotion="fomo", broke="chased it", note="")
    update(stores, bank, NOW + HOUR)
    e = stores[1].entry(id)
    assert (e["stop"], e["first_stop"], e["emotion"], e["broke"], e["note"]) == (1_900.0, 1_900.0, "fomo", "chased it", None) and "OVER_RISK" in e["flags"]


def test_nothing_is_written_while_a_trade_is_being_made(stores, bank):
    bank.trade(ETH, NOW - 60, "BUY", 1, 2000)
    answers = iter([[], [{"product_id": ETH, "side": "LONG", "number_of_contracts": "1", "avg_entry_price": "1", "current_price": "1", "unrealized_pnl": "0"}]])
    ask = bank.__call__
    update((stores[0], stores[1]), lambda url, token: {"positions": next(answers)} if token.endswith("positions") else ask(url, token))
    assert stores[1].entries() == [] and stores[1].get("account")["ts"] == NOW


# Around it -----------------------------------------------------------------------------------------
def test_the_account_stays_out_of_the_backup_and_is_deleted_with_everything_else(stores, bank, filled):  # noqa: F811
    bank.trade(ETH, NOW - 60, "BUY", 1, 2000)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank)
    kept = filled("backup")
    assert not any(k.startswith("account") for k in kept["kv"]) and "fills" not in json.dumps(list(kept))
    assert filled("restore", data=kept) == {}                     # an entry without a stop is allowed when it came from Coinbase
    filled("forget")
    assert filled("own_account") == {"known": None} and stores[1].db.execute("SELECT count(*) FROM fills").fetchone()[0] == 0


def test_the_background_reads_once_an_hour_and_drops_a_key_that_can_suddenly_trade(stores, bank):
    look = lambda now: watch.own_account(*stores, watch.Phone("ro"), Key(), now, bank)
    assert look(NOW) == {"drop_key": False, "alerts": []} and bank.calls
    bank.calls.clear()
    look(NOW + 600)
    assert bank.calls == []
    bank.rights["can_trade"] = True
    r = look(NOW + HOUR)
    assert r["drop_key"] and r["alerts"][0]["title"] == "Cheia Coinbase a fost ștearsă" and bank.calls == ["key_permissions"]
    assert watch.own_account(*stores, watch.Phone(), None, NOW + 9 * HOUR, bank) == {"drop_key": False, "alerts": []}


def test_a_surprise_in_the_account_does_not_stop_the_alerts(stores, bank):
    bank.accounts = "not a list of accounts"
    assert watch.own_account(*stores, watch.Phone(), Key(), NOW, bank) == {"drop_key": False, "alerts": []}
    assert stores[1].db.execute("SELECT detail FROM incidents WHERE code='ACCOUNT_FAILED'").fetchone()[0] == "AttributeError"


def test_open_trades_without_a_stop_raise_no_stop_alert(stores, bank):
    bank.trade(ETH, NOW - 60, "BUY", 1, 2000)
    bank.hold(ETH, "LONG", 1)
    update(stores, bank)
    from cryptonian.scene import real
    assert not [a for a in watch.trade_alerts(real(*stores, NOW), stores[1], watch.Phone()) if ":stop:" in a[0]]


# Spot ----------------------------------------------------------------------------------------------
def test_the_account_says_once_a_day_what_it_may_trade_in_spot_and_for_which_fee(stores, bank):
    desk = stores[1]
    assert spot.fee(desk) == {"share": spot.FEE, "own": False} and spot.sold_in(desk, "PEPE") is None and spot.tradable(desk, "PEPE")
    assert update(stores, bank) == ""
    assert spot.fee(desk) == {"share": 0.006, "own": True}
    assert spot.sold_in(desk, "PEPE") == ["USDC"] and spot.sold_in(desk, "SOL") == ["EUR", "USDC"] and not spot.tradable(desk, "DOGE")
    bank.calls.clear()
    assert update(stores, bank, NOW + HOUR) == "" and "transaction_summary" not in bank.calls and spot.fee(desk)["own"]
    assert update(stores, bank, NOW + DAY) == "" and "transaction_summary" in bank.calls


def test_when_the_spot_rights_are_hidden_the_rest_still_arrives_and_it_asks_again(stores, bank):
    bank.fail = {"products": http(403)}
    assert update(stores, bank) == ""
    known = stores[1].get("account")
    assert known["missing"] == {"spot": "ACCOUNT_NOT_SHOWN_403", "prices": "ACCOUNT_NOT_SHOWN_403"} and known["cash"] and spot.fee(stores[1])["own"] and spot.tradable(stores[1], "DOGE")
    bank.fail = {}
    assert update(stores, bank, NOW + HOUR) == "" and stores[1].get("account")["missing"] == {} and not spot.tradable(stores[1], "DOGE")
