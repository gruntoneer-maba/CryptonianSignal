import datetime as dt
import json

import pytest

from cryptonian import desk as d
from cryptonian import spot
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import CoinbasePublic
from cryptonian.desk import Desk, Refused
from cryptonian.spikes import after_costs
from tests.fakes import FakeCoinbase, spot_product, suspension
from tests.test_app import NOW, filled, phone  # noqa: F401

THIN = {"bids": [(98, 1_000)], "asks": [(102, 1_000)]}
DEEP = {"bids": [(99.95, 1_000)], "asks": [(100.05, 1_000)]}


@pytest.fixture
def market():
    fake = FakeCoinbase(now=NOW)
    fake.spot = [spot_product("PEPE"), spot_product("WIF", usd="300000"), spot_product("BTC", usd="9000000"), spot_product("DUST", usd="249999")]
    fake.books = {"PEPE-USD": DEEP, "WIF-USD": THIN, "BTC-USD": DEEP}
    return fake, CoinbasePublic(fake, clock=lambda: fake.now, sleep=lambda s: None, attempts=1)


@pytest.fixture
def desk(filled):  # noqa: F811
    return Desk(filled.paths[1])


def names(products):
    return [c["coin"] for c in spot.coins(products, NOW)]


def test_only_busy_dollar_pairs_that_can_be_traded_are_listed(market):
    assert names(market[0].spot) == ["BTC", "PEPE", "WIF"]
    for wrong in ({"quote_currency_id": "EUR"}, {"status": "delisted"}, {"trading_disabled": True}, {"cancel_only": True}, {"post_only": True}, {"auction_mode": True},
                  {"view_only": True}, {"is_disabled": True}, {"price": ""}, {"approximate_quote_24h_volume": ""}, {"new_at": None}):
        assert names([spot_product(**wrong)]) == [], wrong


@pytest.mark.parametrize("coin, name, listed", [
    ("USDT", "Tether", False), ("XYZ", "Canadian Dollar", False), ("WBTC", "Wrapped Bitcoin", False), ("NEW", "Coinbase Wrapped Staked ETH", False), ("LSETH", "Liquid Staked ETH", False),
    ("PAXG", "PAX Gold", False), ("GFI", "Goldfinch Protocol", True), ("AGLD", "Adventure Gold", True), ("WAXL", "Wrapped Axelar", True), ("SOL", "Solana", True)])
def test_coins_tied_to_something_else_are_left_out(coin, name, listed):
    assert names([spot_product(coin, base_name=name)]) == ([coin] if listed else [])


def test_the_list_is_read_hourly_and_the_order_books_every_six_hours(market, desk):
    fake, source = market
    spot.update(desk, source, NOW, lambda: False)
    assert len(fake.calls) == 5 and desk.get("spot.costs")["PEPE"]["share"] == pytest.approx(1 - 99.95 / 100.05)
    fake.calls.clear()
    spot.update(desk, source, NOW + 600, lambda: False)
    assert fake.calls == []
    spot.update(desk, source, NOW + HOUR, lambda: False)
    assert len(fake.calls) == 1
    spot.update(desk, source, NOW + 6 * HOUR, lambda: False)
    assert len(fake.calls) == 6


def test_without_a_connection_the_old_list_stays(market, desk):
    fake, source = market
    spot.update(desk, source, NOW, lambda: False)
    fake.fail = [OSError("down")] * 99
    spot.update(desk, source, NOW + DAY, lambda: False)
    assert len(desk.get("spot.list")["coins"]) == 3 and len(fake.fail) == 94           # the list, the notices and three books, then no more


def test_the_screen_marks_costly_coins(market, desk, filled):  # noqa: F811
    assert filled("spot_market")["rows"] == [] and filled("spot_market")["ts"] is None
    spot.update(desk, market[1], NOW, lambda: False)
    rows = {r["coin"]: r for r in filled("spot_market")["rows"]}
    assert rows["WIF"]["dear"] and not rows["PEPE"]["dear"] and rows["PEPE"]["even"] == pytest.approx(0.0111, abs=2e-4)


# Looking for a coin --------------------------------------------------------------------------------
def test_every_coin_can_be_found_also_those_that_are_not_watched(market, desk, filled):  # noqa: F811
    before = filled("search")
    assert before["ts"] is None and len(before["rows"]) == 24 and all(r["futures"] and not r["spot"] for r in before["rows"])
    assert next(r for r in before["rows"] if r["coin"] == "BTC")["price"] > 0
    spot.update(desk, market[1], NOW, lambda: False)
    found = filled("search")
    rows = {r["coin"]: r for r in found["rows"]}
    assert found["ts"] == NOW and [r["coin"] for r in found["rows"]][:4] == ["BTC", "PEPE", "WIF", "DUST"] and len(rows) == 22 + 4          # BTC and PEPE have a future too
    assert rows["DUST"] == {"coin": "DUST", "name": "Dust", "price": 100.0, "change": 0.02, "day_usd": 249_999.0, "futures": False, "spot": True, "watched": False, "ends": None}
    assert rows["BTC"]["futures"] and rows["BTC"]["spot"] and rows["BTC"]["watched"] and rows["PAXG"]["futures"] and not rows["PAXG"]["spot"]


def test_a_phone_that_was_updated_reads_the_whole_list_at_once(market, desk):
    spot.update(desk, market[1], NOW, lambda: False)
    desk.db.execute("DELETE FROM kv WHERE key='spot.all'")
    desk.db.commit()
    spot.update(desk, market[1], NOW + 600, lambda: False)
    assert len(desk.get("spot.all")["coins"]) == 4


def test_a_coin_that_is_not_watched_opens_with_its_cost_unknown(market, desk, filled):  # noqa: F811
    spot.update(desk, market[1], NOW, lambda: False)
    thin, busy = filled("spot_plan", coin="DUST"), filled("spot_plan", coin="BTC")
    assert (thin["watched"], thin["futures"], thin["book"], thin["row"]["price"]) == (False, False, None, 100.0) and thin["least_day_usd"] == 250_000
    assert busy["watched"] and busy["futures"] and filled("coin", coin="BTC")["spot"] and not filled("coin", coin="ETH")["spot"]


# Limits --------------------------------------------------------------------------------------------
def buy(phone, **kw):  # noqa: F811
    return phone("spot_buy", **{**dict(coin="PEPE", price=100.0, usd=30.0, money="paper", exit_rule="target8"), **kw})


@pytest.fixture
def ready(market, desk, filled):  # noqa: F811
    spot.update(desk, market[1], NOW, lambda: False)
    desk.change("spot_budget_usd", 2_000, NOW)
    return filled


def test_a_purchase_is_written_down_with_its_stop_and_its_risk(ready, desk):
    plan = ready("spot_plan", coin="PEPE")
    most, x = plan["exits"]["target8"]["most"]["paper"], plan["exits"]["target8"]
    assert most * x["loss"] == pytest.approx(0.0025 * 2_000) and x["loss"] == pytest.approx(-after_costs(-0.05, plan["book"], 0.005))
    e = desk.entry(buy(ready)["id"])
    assert (e["contracts"], e["stop"], e["first_stop"], e["direction"], e["flags"]) == (pytest.approx(0.3), pytest.approx(95), pytest.approx(95), 1, ["NO_SIGNAL"])
    assert d.risk_of(e) == pytest.approx(1.5) and d.cost_of(e) == pytest.approx(30)
    paper = ready("today")["accounts"][0]
    assert paper["open"] == 1 and paper["leverage"] == 0 and paper["risk_eur"] == pytest.approx(1.5 / 1.25)


def test_futures_and_spot_risk_are_shown_apart_and_added_up(ready, desk):
    buy(ready, usd=30.0)
    future = dict(kind="taken", money="paper", coin="ETH", direction=1, contracts=2, entry=2_000.0, stop=1_950.0, signal="s")
    ready("journal_add", entry=future)
    a = ready("today")["accounts"][0]
    assert a["parts"]["spot"] == {"open": 1, "risk_eur": pytest.approx(1.5 / 1.25)} and a["parts"]["futures"] == {"open": 1, "risk_eur": pytest.approx(10 / 1.25)}
    assert a["risk_eur"] == pytest.approx(11.5 / 1.25) and a["coins_eur"] == pytest.approx(30 / 1.25)
    assert a["fall_eur"] == pytest.approx(0.1 * (30 + 400) / 1.25)                    # both fall at once
    ready("journal_add", entry=dict(future, direction=-1, contracts=4, stop=2_050.0))
    assert ready("today")["accounts"][0]["fall_eur"] == pytest.approx(0.1 * (30 + 400 - 800) / 1.25)      # shorts work the other way


def test_coins_that_coinbase_reports_count_once(ready, desk):
    buy(ready, usd=30.0, money="real")
    assert ready("today")["accounts"][1]["coins_eur"] == pytest.approx(30 / 1.25)
    coins = [{"coin": "PEPE", "amount": 1.0, "price": 100.0, "currency": "USD"}, {"coin": "ODD", "amount": 5.0, "price": None, "currency": None}]
    desk.put("account", {"connected": NOW, "cash": [["USD", 50.0]], "coins": coins})
    assert ready("today")["accounts"][1]["coins_eur"] == pytest.approx(100 / 1.25) and ready("today")["accounts"][0]["coins_eur"] == 0


def test_what_is_held_already_leaves_less_for_the_next_coin(ready, desk):
    before = spot.most(desk, NOW, "paper", 0.0, "target8")
    buy(ready)
    assert spot.most(desk, NOW, "paper", 0.0, "target8") == pytest.approx(before * 3.5 / 5)      # 1.50 of the 5 dollars are at risk already
    assert spot.most(desk, NOW, "real", 0.0, "target8") == pytest.approx(before)
    assert "OVER_RISK" in desk.entry(buy(ready, coin="WIF", usd=80.0)["id"])["flags"]
    assert spot.most(desk, NOW, "paper", 0.0, "target8") == 0


def test_a_real_purchase_is_measured_against_the_whole_account(ready, desk):
    desk.change("equity_eur", 400, NOW)
    assert spot.money(desk, NOW, "real")["risk"] == pytest.approx(0.0025 * 500) and spot.money(desk, NOW, "paper")["risk"] == pytest.approx(5)


def test_broken_limits_are_written_down(ready, desk):
    flags = desk.entry(buy(ready, usd=2_003)["id"])["flags"]
    assert flags == ["NO_SIGNAL", "OVER_RISK", "OVER_BUDGET"]
    assert "AVERAGED_DOWN" in desk.entry(buy(ready, price=97.0, usd=1.0)["id"])["flags"]


def test_without_a_budget_nothing_is_claimed(market, desk, filled):  # noqa: F811
    spot.update(desk, market[1], NOW, lambda: False)
    assert filled("spot_plan", coin="PEPE")["exits"]["trail4"]["most"] == {"paper": None, "real": None}
    assert desk.entry(buy(filled)["id"])["flags"] == ["NO_SIGNAL"]


def test_a_larger_budget_waits_a_day(ready, desk):
    desk.change("spot_budget_usd", 3_000, NOW)
    assert desk.settings(NOW)["spot_budget_usd"] == 2_000 and desk.settings(NOW + DAY)["spot_budget_usd"] == 3_000
    desk.change("spot_budget_usd", 500, NOW)
    assert desk.settings(NOW)["spot_budget_usd"] == 500


@pytest.mark.parametrize("wrong, code", [({"coin": "NONE"}, "NO_SUCH_COIN"), ({"price": 0}, "BAD_ENTRY"), ({"usd": None}, "BAD_AMOUNT"), ({"money": "gold"}, "BAD_MONEY"), ({"exit_rule": "hope"}, "BAD_ENTRY")])
def test_bad_purchases_are_refused(ready, wrong, code):
    assert buy(ready, **wrong) == {"error": code}


def test_a_spot_trade_from_purchase_to_result(ready, desk):
    id = buy(ready, money="real")["id"]
    assert ready("journal_stop", id=id, stop=90.0) == {} and "WIDENED_STOP" in desk.entry(id)["flags"]
    assert ready("journal_close", id=id, exit=110.0, fees=0.4, funding=0)["result_eur"] == pytest.approx((3 - 0.4) / 1.25)
    row = ready("journal")["rows"][0]
    assert row["market"] == "spot" and row["result_eur"] == pytest.approx(2.08)
    mine = ready("performance")["mine"]["real"]
    assert mine["trades"] == 1 and mine["mistakes"] == 1


def test_spot_trades_survive_a_backup(ready, desk):
    buy(ready)
    saved = json.loads(json.dumps(ready("backup")))
    assert ready("restore", data=saved) == {} and desk.entries()[0]["market"] == "spot"
    saved["journal"][0]["coin"] = "<b>"
    assert ready("restore", data=saved) == {"error": "BAD_ENTRY"}


def test_futures_and_spot_do_not_disturb_each_other(ready, desk):
    buy(ready, coin="BTC")
    id = ready("journal_add", entry={"kind": "taken", "money": "paper", "coin": "BTC", "direction": 1, "contracts": 1, "entry": 90.0, "stop": 80.0})["id"]
    assert "AVERAGED_DOWN" not in desk.entry(id)["flags"]
    assert ready("today")["accounts"][0]["open"] == 2


def test_the_owner_can_not_choose_a_made_up_exit_or_rise(desk):
    for key, value in (("spike_rise", 0.01), ("spike_exit", "hope"), ("spikes", 1)):
        with pytest.raises(Refused):
            desk.change(key, value, NOW)


# Coins that Coinbase will stop trading ---------------------------------------------------------------
def utc(*a):
    return int(dt.datetime(*a, tzinfo=dt.timezone.utc).timestamp())


def test_the_date_is_read_from_coinbases_own_words():
    found = spot.endings([suspension("00-USD, ONE-USD and TWO-USD"), suspension("SUMMER-USD", "6 July 2027"),
                          suspension("VAGUE-USD", "a later date"), suspension("NEVER-USD", "31 February 2027"),
                          suspension("PAIR-USDT, ODD-BTC, CRV-EUR"), {"name": "NEW-USD Markets Open", "incident_updates": []}, {"name": None}])
    assert {k: v["at"] for k, v in found.items()} == {"00": utc(2027, 1, 7, 19), "ONE": utc(2027, 1, 7, 19), "TWO": utc(2027, 1, 7, 19),
                                                      "SUMMER": utc(2027, 7, 6, 18), "VAGUE": None, "NEVER": None}
    changed = suspension("ONE-USD")
    changed["incident_updates"].insert(0, {"body": "We will now suspend trading for Coin One (ONE) on 9 January 2027 on or around 9 AM ET."})
    assert spot.endings([changed, suspension("ONE-USD", "1 January 2027")])["ONE"]["at"] == utc(2027, 1, 9, 14)        # the newest words count


def test_notices_are_read_every_six_hours_and_outlive_the_page(market, desk):
    fake, source = market
    fake.notices = [suspension("PEPE-USD", "7 January 2027")]
    spot.update(desk, source, NOW, lambda: False)
    end = spot.ends(desk)["PEPE"]["at"]
    fake.calls.clear()
    spot.update(desk, source, NOW + 5 * HOUR, lambda: False)
    assert not [c for c in fake.calls if "status." in c]
    fake.notices = []
    spot.update(desk, source, NOW + 6 * HOUR, lambda: False)
    assert [c for c in fake.calls if "status." in c] and "PEPE" in spot.ends(desk)
    spot.update_endings(desk, source, end + 31 * DAY)
    assert spot.ends(desk) == {}


def test_when_the_notices_can_not_be_read_the_old_ones_stay_and_it_tries_again(market, desk):
    fake, source = market
    fake.notices = [suspension("PEPE-USD", "7 January 2027")]
    spot.update_endings(desk, source, NOW)
    fake.fail = [OSError("down")]
    spot.update_endings(desk, source, NOW + 7 * HOUR)
    assert "PEPE" in spot.ends(desk) and desk.get("spot.ends")["ts"] == NOW


def test_every_screen_with_the_coin_carries_the_warning(market, desk, filled):  # noqa: F811
    fake, source = market
    fake.spot[0]["price_percentage_change_24h"] = "40"
    fake.notices = [suspension("PEPE-USD", "7 January 2027")]
    spot.update(desk, source, NOW, lambda: False)
    rows = {r["coin"]: r for r in filled("spot_market")["rows"]}
    assert rows["PEPE"]["ends"]["at"] and rows["BTC"]["ends"] is None
    assert filled("spikes")["risen"][0]["ends"]["at"] and filled("spot_plan", coin="PEPE")["ends"]["link"].startswith("https://") and filled("spot_plan", coin="BTC")["ends"] is None
