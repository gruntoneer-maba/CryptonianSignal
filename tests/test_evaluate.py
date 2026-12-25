"""The whole test procedure on made-up prices, with a shortened calendar."""
import json
from dataclasses import replace

import pytest

from cryptonian import cli
from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.contracts import CONTRACTS
from cryptonian.evaluate import (Calendar, Coin, CoinList, Locked, MadeUp, Stored, after_last_hole, choose, evaluate, freeze_coins,
                                 load_coins, open_holdout, render, run_window)
from cryptonian.store import Store
from cryptonian.strategies import GRIDS, Breakout, Trend
from cryptonian.validation import ExperimentLog, HoldoutUsed
from tests.sim import T0

H4 = 4 * HOUR
SHORT = Calendar(proxy_start=0, native_start=600 * DAY, holdout_start=720 * DAY, train=200 * DAY, test=100 * DAY,
                 embargo=10 * DAY, min_training_trades=10)
FAST = {"A-trend": {"timeframe": (H4,), "slow": (50, 100), "stop_atr": (2.0, 3.0)},
        "B-breakout": {"timeframe": (H4,), "channel": (20, 40), "volume": (1.5,)}}


def test_the_real_calendar_is_the_approved_one():
    c = Calendar()
    day = lambda *a: int(__import__("datetime").datetime(*a, tzinfo=__import__("datetime").timezone.utc).timestamp())
    assert (c.proxy_start, c.native_start, c.holdout_start) == (day(2016, 1, 1), day(2025, 7, 18), day(2026, 7, 1))
    windows = c.windows()
    assert len(windows) == 6
    for (a, b), (x, y) in windows:
        assert (b - a, x - b, y - x) == (3 * 365 * DAY, 30 * DAY, 365 * DAY)
        assert y <= c.native_start
    assert all(p[1][1] == q[1][0] for p, q in zip(windows, windows[1:]))       # test years join up
    (a, b) = c.final_training()
    assert b == c.native_start - 30 * DAY and b - a == 3 * 365 * DAY


SOURCE = MadeUp(seed=3, coins=("BTC", "ETH"), calendar=SHORT)


def test_a_window_trades_only_inside_itself_but_is_warmed_up_before():
    r = run_window(SOURCE, "PROXY", ("BTC", "ETH"), Trend(H4, 50, 2.0), 210 * DAY, 310 * DAY)
    assert r.trades and min(t.opened for t in r.trades) >= 210 * DAY and max(t.closed for t in r.trades) <= 310 * DAY
    assert min(s.time for s in r.signals) < 215 * DAY               # warm: no 33-day wait inside the window
    assert (r.equity[0][0], r.equity[-1][0]) == (210 * DAY + HOUR, 310 * DAY)
    assert r.start_equity == 50_000


def test_a_window_never_uses_prices_after_its_end():
    a = run_window(SOURCE, "PROXY", ("BTC",), Trend(H4, 50, 2.0), 210 * DAY, 310 * DAY)
    longer = run_window(SOURCE, "PROXY", ("BTC",), Trend(H4, 50, 2.0), 210 * DAY, 410 * DAY)
    assert a.trades and [t for t in a.trades if t.closed < 310 * DAY] == [t for t in longer.trades if t.closed < 310 * DAY]


def test_shorts_are_left_out_for_coins_that_do_not_allow_them():
    r = run_window(MadeUp(3, ("BTC", "ETH"), SHORT, no_shorts=("ETH",)), "PROXY", ("BTC", "ETH"), Trend(H4, 50, 2.0), 210 * DAY, 510 * DAY)
    assert {(t.underlying, t.direction) for t in r.trades} == {("BTC", 1), ("BTC", -1), ("ETH", 1)}
    longs = run_window(SOURCE, "PROXY", ("BTC",), Trend(H4, 50, 2.0), 210 * DAY, 510 * DAY, directions=(1,))
    assert {t.direction for t in longs.trades} == {1}


def test_made_up_coins_stay_tradable_when_their_price_collapses():
    # Over ten years a random walk can lose 99.99%. Prices near the smallest tick would break the stops.
    for coin, m in MadeUp(3, ("BTC", "ETH", "XRP"), Calendar(), trend=0.3).markets("PROXY").items():
        assert min(b.low for b in m.bars) > 10_000 * m.spec.tick, coin


def test_doubled_costs_hurt():
    a, b = (run_window(SOURCE, "PROXY", ("BTC",), Trend(H4, 50, 2.0), 210 * DAY, 510 * DAY, cost_multiplier=k) for k in (1.0, 2.0))
    assert sum(t.fees for t in b.trades) > 1.5 * sum(t.fees for t in a.trades)


def test_the_best_setting_is_chosen_among_those_that_trade_enough():
    scores = {("a",): (0.5, 9), ("b",): (0.1, 10), ("c",): (0.2, 30)}
    assert choose(scores, minimum=10) == ("c",)
    assert choose(scores, minimum=31) is None


def test_a_series_starts_after_a_long_hole():
    bars = [Bar(i * HOUR, 1, 1, 1, 1, 1) for i in (0, 1, 2, 5, 6, 5_000, 5_001)]
    assert [b.start // HOUR for b in after_last_hole(bars)] == [5_000, 5_001]
    assert after_last_hole(bars[:5]) == bars[:5]


def by_name(report):
    return {s["strategy"]: s for s in report["strategies"]}


def test_prices_without_an_edge_are_rejected(tmp_path):
    report = evaluate(SOURCE, tmp_path / "log.sqlite", grids=FAST)
    assert all(s["verdict"] == "FAIL" for s in report["strategies"])
    for s in report["strategies"]:
        # Failing on BTC and ETH ends it: nothing further is looked at.
        assert s["all coins"] is None and s["confirmation"] is None and s["holdout"] is None
    assert report["trials"] == 24                                    # never fewer than the approved plan
    assert ExperimentLog(tmp_path / "log.sqlite").trials() == 4 + 2
    assert "MADE UP" in render(report) and "FAIL" in render(report)


def test_the_same_run_gives_the_same_report(tmp_path):
    grids = {"B-breakout": FAST["B-breakout"]}
    a, b = (evaluate(SOURCE, tmp_path / n, grids=grids) for n in ("a", "b"))
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


def test_a_strong_planted_trend_passes_every_stage_up_to_the_holdout(tmp_path):
    # This market was picked because every check passes on it. The point is to walk through all the stages.
    longer = replace(SHORT, native_start=800 * DAY, holdout_start=950 * DAY)
    easy = MadeUp(seed=14, coins=("BTC", "ETH", "SOL", "XRP", "ZEC", "SUI"), calendar=longer, trend=0.6)
    grids = {"A-trend": {"timeframe": (H4,), "slow": (50,), "stop_atr": (2.0, 3.0)}}
    report = evaluate(easy, tmp_path / "log.sqlite", grids=grids)
    a = report["strategies"][0]
    failed = [c for stage in ("BTC and ETH", "all coins", "confirmation") for c in (a[stage] or {"checks": []})["checks"] if not c["passed"]]
    assert failed == [] and a["verdict"] == "CANDIDATE"
    assert [c["rule"] for c in a["all coins"]["checks"]] == list(range(1, 15))
    assert "INVALID_STOP" not in a["all coins"]["figures"]["blocked"]
    assert "| 15 |" in render(report) and "No strategy passed" not in render(report)
    assert open_holdout(easy, json.loads(json.dumps(report)), "A-trend", tmp_path / "h.json")["rule"] == 16


def test_a_setting_that_rarely_trades_is_never_chosen(tmp_path):
    both = {"B-breakout": {"timeframe": (H4, DAY), "channel": (20,), "volume": (1.5,)}}
    report = evaluate(SOURCE, tmp_path / "log.sqlite", grids=both)
    # Daily candles, which the owner dropped for this reason, trade too rarely to qualify.
    assert all(w["setting"] is None or w["setting"]["timeframe"] == H4 for w in report["strategies"][0]["windows"])


# The lock on real prices ------------------------------------------------------------------------
def quotes(store, coin, days, hours=24, spread=2.0):
    from cryptonian.coinbase import Snapshot
    base = {f: None for f in Snapshot._fields}
    for d in range(days):
        for h in range(hours):
            store.save_snapshot(Snapshot(**dict(base, product_id=CONTRACTS[coin].product_id, ts=T0 + d * DAY + h * HOUR, spread_bps=spread,
                                                bid_depth_25bps=1e6, ask_depth_25bps=1e6, overnight_long=0.2, overnight_short=0.25)))


def candles(store, coin, price):
    from cryptonian.contracts import SPOT_PROXY
    bars = [Bar(T0 + i * HOUR, price, price * 1.01, price * 0.99, price, 1e6) for i in range(-24 * 40, 24 * 14)]
    store.save_candles(CONTRACTS[coin].product_id, bars, 0)
    store.save_candles(SPOT_PROXY[coin], [Bar(T0 - i * HOUR, price, price, price, price, 1) for i in range(1, 18_000)], 0)


def test_the_coin_list_needs_14_days_of_quotes_and_freezes_once(tmp_path):
    store, path = Store(tmp_path / "d.sqlite"), tmp_path / "coins.json"
    for coin, price in (("BTC", 50_000.0), ("ETH", 2_000.0), ("SOL", 100.0)):
        candles(store, coin, price)
        quotes(store, coin, 13)
    with pytest.raises(Locked, match="14"):
        freeze_coins(store, path, {}, now=T0 + 13 * DAY)
    for coin in ("BTC", "ETH", "SOL"):
        quotes(store, coin, 14, spread=2.0 if coin != "SOL" else 40.0)
    frozen = freeze_coins(store, path, {}, now=T0 + 14 * DAY)
    assert [c.name for c in frozen.coins] == ["BTC", "ETH"]           # SOL's spread is too wide
    assert frozen.coins[0].half_spread_bps == 1.0 and frozen.coins[0].margin_short == 0.25
    assert load_coins(path) == frozen
    with pytest.raises(Locked, match="already"):
        freeze_coins(store, path, {}, now=T0 + 20 * DAY)


def test_a_day_with_only_a_few_hours_of_quotes_does_not_count(tmp_path):
    store = Store(tmp_path / "d.sqlite")
    quotes(store, "BTC", 14, hours=10)
    assert store.quote_days(CONTRACTS["BTC"].product_id) == 0


def test_real_prices_are_refused_without_a_frozen_list(tmp_path):
    with pytest.raises(Locked, match="frozen"):
        load_coins(tmp_path / "none.json")
    args = ["--db", str(tmp_path / "d.sqlite"), "evaluate", "--data", "REAL"]
    assert cli.main(args) == 1


def test_stored_prices_stop_where_the_holdout_starts(tmp_path):
    store, cal = Store(tmp_path / "d.sqlite"), Calendar()
    near = cal.holdout_start
    store.save_candles(CONTRACTS["BTC"].product_id, [Bar(near + i * HOUR, 1_000, 1_000, 1_000, 1_000, 1) for i in range(-50, 50)], 0)
    store.save_candles("BTC-USD", [Bar(cal.native_start + i * HOUR, 1_000, 1_000, 1_000, 1_000, 1) for i in range(-50, 50)], 0)
    frozen = CoinList(0, (Coin("BTC", True, 1.0, 0.2, 0.2),))
    source = Stored(str(tmp_path / "d.sqlite"), str(tmp_path / "c.json"), frozen.coins)
    assert source.markets("PROXY")["BTC"].bars[-1].start < cal.native_start
    assert source.markets("NATIVE")["BTC"].bars[-1].start < cal.holdout_start
    assert source.markets("HOLDOUT")["BTC"].bars[-1].start >= cal.holdout_start
    assert source.markets("PROXY")["BTC"].costs.half_spread_bps > 1.0    # recorded spread plus tick rounding


def test_the_holdout_opens_once_and_only_for_a_strategy_that_passed(tmp_path):
    passed = {"data": "MADE UP", "strategies": [{"strategy": "B-breakout", "verdict": "CANDIDATE", "deflated": 0.99,
              "final": {"timeframe": H4, "channel": 20, "volume": 1.5}, "past_r": [1.0, -1.0, 0.5] * 40, "directions": [1, -1]}]}
    failed = json.loads(json.dumps(passed).replace("CANDIDATE", "FAIL"))
    with pytest.raises(Locked, match="did not pass"):
        open_holdout(SOURCE, failed, "B-breakout", tmp_path / "h.json")
    assert not (tmp_path / "h.json").exists()
    out = open_holdout(SOURCE, passed, "B-breakout", tmp_path / "h.json")
    assert out["rule"] == 16
    with pytest.raises(HoldoutUsed):
        open_holdout(SOURCE, passed, "B-breakout", tmp_path / "h.json")


def test_only_the_best_candidate_may_open_the_holdout(tmp_path):
    base = {"verdict": "CANDIDATE", "final": {"timeframe": H4, "channel": 20, "volume": 1.5}, "past_r": [1.0], "directions": [1, -1]}
    report = {"data": "MADE UP", "strategies": [dict(base, strategy="B-breakout", deflated=0.96), dict(base, strategy="F-squeeze", deflated=0.99)]}
    with pytest.raises(Locked, match="F-squeeze"):
        open_holdout(SOURCE, report, "B-breakout", tmp_path / "h.json")


def test_the_evaluate_command_runs_on_made_up_prices(tmp_path, capsys, monkeypatch):
    import cryptonian.evaluate as ev
    monkeypatch.setattr(ev, "MADE_UP_CALENDAR", SHORT)
    monkeypatch.setattr(ev, "GRIDS", {"B-breakout": FAST["B-breakout"]})
    monkeypatch.chdir(tmp_path)
    assert cli.main(["evaluate", "--data", "MADE-UP", "--workers", "1"]) == 0
    out = capsys.readouterr().out
    assert "MADE UP" in out and "| 7 |" in out
    assert not (tmp_path / "data").exists()                              # nothing lands in the real records
