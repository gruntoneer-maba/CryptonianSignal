import json

import pytest

from cryptonian import app, scene
from cryptonian.approved import Approved
from cryptonian.bars import DAY, HOUR
from cryptonian.coinbase import Snapshot
from cryptonian.contracts import CONTRACTS
from cryptonian.desk import Desk
from cryptonian.rehearsal import made_up_prices
from cryptonian.store import Store

NOW = 20_812 * DAY + 12 * HOUR + 90


class App:
    def __init__(self, folder):
        self.paths = str(folder / "market.sqlite"), str(folder / "signals.sqlite")
        self.clock = NOW

    def __call__(self, view, **a):
        return json.loads(app.call(*self.paths, view, json.dumps(a), self.clock))


@pytest.fixture
def phone(tmp_path):
    return App(tmp_path)


def quote(coin, ts, price, **kw):
    v = dict(product_id=CONTRACTS[coin].product_id, ts=ts, server_time=ts, last=price, index_price=price * 0.999, settlement_price=price, bid=price,
             ask=price, spread_bps=4.0, bid_depth_25bps=9.0, ask_depth_25bps=9.0, open_interest=1_000.0, volume_24h=500.0, funding_rate=0.00002,
             funding_time=ts // HOUR * HOUR, intraday_long=0.1, intraday_short=0.1, overnight_long=0.2, overnight_short=0.25, session_open=1)
    return Snapshot(**{**v, **kw})


@pytest.fixture
def filled(phone):
    """Made-up prices put where real ones would be."""
    recording, desk = Store(phone.paths[0]), Desk(phone.paths[1])
    end = NOW // HOUR * HOUR
    for coin, bars in made_up_prices(("BTC", "ETH"), 41, 2, start=end - 41 * DAY).items():
        desk.save_candles(CONTRACTS[coin].product_id, bars, NOW)
        for h in range(30, -1, -1):
            recording.save_snapshot(quote(coin, NOW - 60 - h * HOUR, bars[-1].close))
    desk.put("eurusd", {"rate": 1.25, "ts": NOW})
    return phone


def test_an_empty_phone_shows_every_screen_without_failing(phone):
    for view in ("today", "board", "market", "strategies", "performance", "journal", "settings", "backup"):
        assert "error" not in phone(view), view
    t = phone("today")
    assert t["stand_aside"] == "NO_STRATEGY_PASSED" and t["signals"] == [] and t["feed"]["stale"] and t["days"] == 0
    assert phone("coin", coin="BTC")["row"] is None


def test_no_strategy_ever_runs_on_real_prices_until_one_is_approved(filled, monkeypatch):
    def forbidden(*a, **k):
        raise AssertionError("a strategy was run on real prices")
    monkeypatch.setattr("cryptonian.strategies._Rule.decide", forbidden)
    monkeypatch.setattr("cryptonian.benchmarks.SimpleTrend.decide", forbidden)
    for view in ("today", "board", "market", "strategies", "performance", "journal"):
        assert filled(view)["label"] == "REAL"
    t = filled("today")
    assert t["stand_aside"] == "NO_STRATEGY_PASSED" and t["signals"] == t["positions"] == []
    assert filled("performance")["curves"] == {}
    assert {r["status"] for r in filled("strategies")["rows"]} == {"NOT_TESTED", "WAITS_FOR_HISTORY", "RESEARCH_ONLY"}


def test_futures_and_spot_signals_are_apart_and_both_stand_aside(filled):
    x = filled("signals")
    assert x["futures"]["stand_aside"] == "NO_STRATEGY_PASSED" and x["spot"]["stand_aside"] == "NO_SPOT_STRATEGY"
    assert x["futures"]["signals"] == x["futures"]["sent"] == x["spot"]["signals"] == [] and len(x["futures"]["steps"]) == 6
    old = {"key": "k", "action": "LONG", "coin": "ETH", "strategy": "A-trend", "time": NOW - DAY}
    Desk(filled.paths[1]).remember_signal("k", NOW - DAY, old)
    assert filled("signals")["futures"]["sent"] == [old]


def test_the_market_screen_reads_the_recording(filled):
    m = filled("market")
    btc = m["rows"][0]
    assert btc["coin"] == "BTC" and not btc["stale"] and btc["regime"] in ("trending", "ranging", "stressed")
    assert btc["basis"] == pytest.approx(1 / 0.999 - 1) and btc["funding"] == 0.00002
    assert btc["open_interest"] == pytest.approx(1_000 * 0.01 * btc["price"])
    c = filled("coin", coin="ETH")
    assert len(c["funding"]) == 31 and len(c["open_interest"]) == 31 and len(c["basis"]) == 31 and c["margin"] == {"long": 0.2, "short": 0.25}
    assert c["problems"] == [] and len(c["candles"]) == 120


def test_old_quotes_are_marked_stale_and_block_the_coin(filled):
    filled.clock = NOW + 2 * HOUR
    assert filled("today")["feed"]["stale"] and filled("market")["rows"][0]["stale"]
    assert "STALE_DATA" in filled("coin", coin="BTC")["problems"]


def test_a_changed_contract_blocks_its_coin(filled):
    Store(filled.paths[0]).log(NOW - 60, CONTRACTS["ETH"].product_id, "CONTRACT_CHANGED", "x")
    assert filled("coin", coin="ETH")["problems"] == ["CONTRACT_CHANGED"] and filled("coin", coin="BTC")["problems"] == []


def test_the_calculator_agrees_with_the_risk_engine_and_explains_a_small_account(filled):
    r = filled("calculate", coin="ETH", direction=1, entry=2_000.0, stop=1_900.0, equity_eur=10_000.0)
    p = r["plan"]
    assert p["blocked"] is None and p["contracts"] == 2 and p["loss_eur"] <= 25.0
    assert p["leverage"] == pytest.approx(2 * 0.1 * 2_004 / 12_500, rel=0.01)
    small = filled("calculate", coin="ETH", direction=1, entry=2_000.0, stop=1_900.0, equity_eur=500.0)
    assert small["plan"]["blocked"] == "SMALLEST_CONTRACT_EXCEEDS_RISK" and small["what_if"] == []
    enough = filled("calculate", coin="ETH", direction=1, entry=2_000.0, stop=1_900.0, equity_eur=small["smallest_account_eur"] + 0.01)
    less = filled("calculate", coin="ETH", direction=1, entry=2_000.0, stop=1_900.0, equity_eur=small["smallest_account_eur"] - 0.01)
    assert enough["plan"]["contracts"] == 1 and less["plan"]["contracts"] == 0


def test_what_if_shows_the_liquidation_that_too_many_contracts_would_bring(filled):
    r = filled("calculate", coin="ETH", direction=1, entry=2_000.0, stop=1_900.0, equity_eur=200.0, contracts=3, moves=[-0.3, -0.05, 0.1])
    assert [x["liquidated"] for x in r["what_if"]] == [True, False, False]
    assert r["what_if"][2]["result_eur"] == pytest.approx((0.3 * 200 - 2 * 3 * (0.0005 * 200 + 0.12)) / 1.25)
    assert r["leverage"] == pytest.approx(600 / 250)


@pytest.mark.parametrize("bad", [dict(coin="XYZ"), dict(direction=2), dict(stop=2_100.0), dict(entry=0), dict(equity_eur=-5), dict(equity_eur=None),
                                 dict(contracts=1.5), dict(contracts=-1), dict(moves=[-1.0]), dict(moves=["x"])])
def test_the_calculator_refuses_nonsense(filled, bad):
    good = dict(coin="ETH", direction=1, entry=2_000.0, stop=1_900.0, equity_eur=10_000.0)
    assert "error" in filled("calculate", **{**good, **bad})


def test_unknown_views_and_entries_are_errors_not_crashes(phone):
    assert phone("nothing") == {"error": "NO_SUCH_VIEW"}
    assert phone("signal", key="x") == {"error": "NO_SUCH_SIGNAL"}
    assert phone("journal_close", id=9, exit=1, fees=0, funding=0) == {"error": "NO_SUCH_ENTRY"}
    assert phone("restore", data={"schema": 1}) == {"error": "NOT_A_BACKUP"}
    assert phone("reviewed", money="paper") == {"error": "NOTHING_TO_REVIEW"}


def test_the_journal_from_entry_to_performance(filled):
    add = lambda **kw: filled("journal_add", entry={**dict(kind="taken", money="paper", coin="ETH", direction=1, contracts=1, entry=2_000.0,
                                                            stop=1_950.0, signal="s"), **kw})
    good, bad = add()["id"], add(coin="BTC", entry=50_000.0, stop=49_000.0, signal=None, emotion="fomo")["id"]
    assert filled("today")["accounts"][0]["open"] == 2
    assert filled("today")["accounts"][0]["risk_eur"] == pytest.approx((5 + 10) / 1.25)
    assert filled("journal_close", id=good, exit=2_100.0, fees=0.5, funding=0.25)["result_eur"] == pytest.approx((10 - 0.75) / 1.25)
    filled("journal_close", id=bad, exit=49_000.0, fees=0.0, funding=0.0, broke="chased the price")
    add(kind="skipped")
    p = filled("performance")
    mine = p["mine"]["paper"]
    assert (mine["trades"], mine["mistakes"], p["skipped"]) == (2, 1, 1)
    assert mine["mistakes_eur"] == pytest.approx(-8.0) and mine["followed_eur"] == pytest.approx(7.4) and mine["funding_eur"] == pytest.approx(0.2)
    assert set(mine["by_flag"]) == {"NO_SIGNAL", "ADMITTED"} and mine["by_mood"]["fomo"][0] == 1
    assert p["mine"]["real"]["trades"] == 0


def test_the_first_screen_shows_what_was_recorded_and_no_result_before_a_strategy_passed(filled):
    b = filled("board")
    assert b["paper"] is None and b["signals"] == [] and b["stand_aside"] == "NO_STRATEGY_PASSED"
    assert [c["coin"] for c in b["charts"]] == ["BTC", "ETH"] and all(len(c["candles"]) == 72 and len(c["candles"][0]) == 6 for c in b["charts"])
    assert len(b["wave"]["hours"]) == 48 and b["wave"]["hours"][-1][0] == NOW // HOUR * HOUR - HOUR
    assert [r["coin"] for r in b["market"]] == ["BTC", "ETH"] and all(len(r["trail"]) == 24 for r in b["market"])
    steps = {x["name"]: x["steps"] for x in b["steps"]}
    assert steps["A-trend"] == ["done", "now", "later", "later"]
    assert steps["D-crowded"] == ["now", "later", "later", "later"] and steps["E-basis"] == []


def test_the_paper_total_is_the_sum_of_the_strategies(phone):
    phone("change", key="demo", value=True)
    b, p = phone("board"), phone("performance")
    total = b["paper"]
    assert b["label"] == "MADE_UP" and total["trades"] == sum(x["trades"] for x in p["strategies"]) and total["wins"] == sum(x["wins"] for x in p["strategies"])
    open_now = sum(x["result_eur"] for x in b["positions"])
    fees = sum(x["net_eur"] for x in p["strategies"])  # closed trades only, so the rest must come from open ones and their costs
    assert total["result_eur"] == pytest.approx(fees + open_now, abs=60)
    assert total["line"][-1][1] == total["result_eur"] and total["fall_eur"] >= 0 and len(total["last"]) == 4
    assert {x["name"]: x["steps"] for x in b["steps"]}["A-trend"][:3] == ["done"] * 3


def test_made_up_mode_shows_a_full_signal_and_protects_the_real_journal(phone):
    phone("change", key="demo", value=True)
    t = phone("today")
    assert t["label"] == "MADE_UP" and t["stand_aside"] is None and t["positions"]
    s = phone("signal", key=t["signals"][0]["key"])
    for field in ("contract", "direction", "strategy", "time", "zone", "stop", "expires", "reason", "against", "history", "candles"):
        assert s[field] not in (None, "", []), field
    paper = s["accounts"]["paper"]
    for field in ("contracts", "notional_eur", "leverage", "margin_eur", "cost_eur", "funding_eur", "loss_eur"):
        assert paper[field] is not None, field
    assert paper["loss_eur"] <= 0.0025 * 50_000 / 1.1 and s["label"] == "MADE_UP"
    assert "confidence" not in json.dumps(s)
    assert phone("journal")["read_only"] and phone("journal_add", entry={}) == {"error": "MADE_UP_IS_READ_ONLY"}
    p = phone("performance")
    assert set(p["curves"]) == {"A-trend", "B-breakout", "C-pullback", "F-squeeze", "cash", "btc", "trend"} and p["mine"]["paper"]["mistakes"] > 0
    assert {r["name"]: r["status"] for r in phone("strategies")["rows"]}["C-pullback"] == "PAUSED"
    phone("change", key="demo", value=False)
    assert phone("today")["label"] == "REAL" and phone("journal")["rows"] == []


def test_the_made_up_story_does_not_depend_on_the_date():
    a, b = scene.made_up(20_812), scene.made_up(20_999)
    shape = lambda s: [(n, len(e.out.trades), [x.action for x in e.out.signals][-3:]) for n, e in sorted(s.engines.items())]
    assert shape(a) == shape(b)


def test_an_approved_strategy_trades_on_paper_from_its_start_and_is_labelled(filled):
    """What will happen once something passes, tried on made-up prices."""
    recording, desk = Store(filled.paths[0]), Desk(filled.paths[1])
    since = NOW // DAY * DAY - 5 * DAY
    chosen = Approved("F-squeeze", {"timeframe": 4 * HOUR, "window": 10, "share": 0.25}, (1, -1), ("BTC", "ETH"), (), since)
    s = scene.real(recording, desk, NOW, (chosen,))
    engine = s.engines["F-squeeze"]
    assert s.label == "REAL" and engine.now == s.now == NOW // HOUR * HOUR
    assert all(x.time >= since for x in engine.out.signals)
    assert app.today(s, desk, recording, {})["stand_aside"] in ("NO_SETUP", "ALL_BLOCKED", None)
    only_long = scene.real(recording, desk, NOW, (chosen._replace(directions=(1,), since=0),))
    assert {x.action for x in only_long.engines["F-squeeze"].out.signals} <= {"LONG", "EXIT"}


def test_the_drawdown_stop_needs_a_review_and_a_day(filled):
    id = filled("journal_add", entry=dict(kind="taken", money="paper", coin="BTC", direction=1, contracts=100, entry=50_000.0, stop=1_000.0, signal="s"))["id"]
    filled("journal_close", id=id, exit=44_000.0, fees=0, funding=0)
    assert [x["reason"] for x in filled("today")["limits"]] == ["DRAWDOWN_HALT"]
    assert filled("reviewed", money="paper") == {}
    assert filled("today")["limits"][0]["reason"] == "REVIEWED"
    filled.clock += DAY
    assert filled("today")["limits"] == []


def test_forget_clears_the_desk_but_not_the_recording(filled):
    filled("change", key="equity_eur", value=500)
    filled("forget")
    assert filled("settings")["values"]["equity_eur"] is None
    assert Store(filled.paths[0]).count("snapshots") == 62


def test_checking_the_device(phone):
    assert phone("check")["same"]
