import pytest

from cryptonian.backtest import Outage, run
from cryptonian.bars import HOUR, Bar
from cryptonian.costs import CostModel
from cryptonian.margin import MarginModel
from tests.sim import BTC, ETH, FREE, T0, Script, flat, go, market, put

EQ = 10_000.0  # 0.25% risk = 25; one ETH contract is 0.1, so a 50-point stop risks 5 -> 5 contracts


def one(bars, plan, equity=EQ, **kw):
    mk = {k: kw.pop(k) for k in ("costs", "funding", "margin", "closures", "margin_changes") if k in kw}
    return run([(market(bars, **mk), Script(plan))], equity, **kw)


def test_signal_fills_at_the_next_open_not_the_signal_close():
    bars = flat(6)
    put(bars, 3, o=1_004, c=1_004)
    r = one(bars, {3: go("LONG", stop=950), 5: go("EXIT")})
    t = r.trades[0]
    assert (t.opened, t.entry) == (T0 + 3 * HOUR, 1_004)
    assert (t.closed, t.exit, t.exit_reason) == (T0 + 5 * HOUR, 1_000, "SIGNAL")


def test_size_assumes_the_worst_entry_inside_the_zone():
    r = one(flat(5), {2: go("LONG", stop=950)})
    # entry zone is a quarter of the 50-point stop distance: worst entry 1,012.5, risk 6.25 -> 4 contracts
    assert r.trades[0].contracts == 4


def test_entry_is_skipped_when_price_has_left_the_zone():
    bars = flat(6)
    put(bars, 3, o=1_020, c=1_020)
    r = one(bars, {3: go("LONG", stop=950)})
    assert r.trades == [] and r.blocks["ENTRY_ZONE_MISSED"] == 1


def test_stop_and_target_in_one_candle_counts_as_the_stop():
    bars = flat(6)
    put(bars, 4, h=1_200, l=900)
    t = one(bars, {3: go("LONG", stop=950, target=1_100)}).trades[0]
    assert (t.exit, t.exit_reason) == (950, "STOP")
    assert t.net == pytest.approx(-0.1 * 50 * t.contracts)


def test_target_needs_price_to_trade_through_it():
    bars = flat(7)
    put(bars, 4, h=1_100)
    put(bars, 5, h=1_100.5)
    t = one(bars, {3: go("LONG", stop=950, target=1_100)}).trades[0]
    assert (t.closed, t.exit, t.exit_reason) == (T0 + 6 * HOUR, 1_100, "TARGET")


def test_stop_can_be_hit_in_the_entry_candle():
    bars = flat(5)
    put(bars, 3, l=940)
    t = one(bars, {3: go("LONG", stop=950)}).trades[0]
    assert t.exit_reason == "STOP" and t.closed == T0 + 4 * HOUR


def test_gap_through_the_stop_fills_at_the_open():
    bars = flat(6)
    put(bars, 4, o=900, c=900)
    t = one(bars, {3: go("LONG", stop=950)}).trades[0]
    assert (t.exit, t.exit_reason) == (900, "STOP_GAP")
    assert t.r_multiple < -1.5


def test_short_stop_gap_is_symmetrical():
    bars = flat(6)
    put(bars, 4, o=1_100, c=1_100)
    t = one(bars, {3: go("SHORT", stop=1_050)}).trades[0]
    assert t.exit == 1_100 and t.gross == pytest.approx(-0.1 * 100 * t.contracts)


def test_costs_and_slippage_reduce_the_result():
    c = CostModel(fee_rate=0, fee_per_contract=0.5, half_spread_bps=5, slippage_bps=5, stop_slippage_bps=0, liquidation_fee_rate=0)
    t = one(flat(6), {3: go("LONG", stop=950), 5: go("EXIT")}, costs=c).trades[0]
    assert (t.entry, t.exit) == (1_001, 999)
    assert t.net == pytest.approx(t.contracts * (-0.2 - 1.0))


def test_funding_is_charged_for_each_hour_held():
    r = one(flat(8), {3: go("LONG", stop=950), 6: go("EXIT")}, funding=0.0001)
    t = r.trades[0]
    assert t.funding == pytest.approx(-3 * t.contracts * 100 * 0.0001)  # held over 3 hour ends
    assert r.funding_hours == {"ASSUMED": 3}


def test_final_equity_equals_start_plus_every_trade():
    bars = flat(40)
    for i in range(5, 40, 7):
        put(bars, i, o=1_000 + i, h=1_030 + i, l=960 - i, c=990 + i)
    c = CostModel(0.0005, 0.2, 2, 1, 10, 0.01)
    plan = {i: go("SHORT", stop=1_100) if i // 4 % 2 else go("LONG", stop=900) for i in range(2, 38, 4)}
    r = one(bars, plan, costs=c, funding=0.0001)
    assert len(r.trades) >= 3
    assert r.equity[-1][1] == pytest.approx(EQ + sum(t.net for t in r.trades))


def test_open_position_is_closed_and_labelled_at_the_end():
    assert one(flat(5), {3: go("LONG", stop=950)}).trades[0].exit_reason == "END_OF_DATA"


def test_stop_can_be_tightened_but_never_widened():
    bars = flat(9)
    put(bars, 7, l=960)
    plan = {3: go("LONG", stop=950), 4: go("HOLD", stop=980), 5: go("HOLD", stop=900)}
    t = one(bars, plan).trades[0]
    assert (t.exit, t.initial_stop) == (980, 950)


def test_opposite_signal_only_closes():
    r = one(flat(8), {3: go("LONG", stop=950), 5: go("SHORT", stop=1_050)})
    assert [(t.direction, t.exit_reason) for t in r.trades] == [(1, "SIGNAL")]


def test_too_small_an_account_gets_no_trades_and_a_reason():
    r = one(flat(6), {3: go("LONG", stop=950)}, equity=200.0)
    assert r.trades == [] and r.blocks["SMALLEST_CONTRACT_EXCEEDS_RISK"] == 1


def test_overleveraged_account_is_liquidated_before_its_distant_stop():
    # Bypass the owner's limits on purpose, to prove the liquidation model works.
    bars = flat(8)
    put(bars, 5, l=700)
    c = CostModel(0, 0, 0, 0, 0, liquidation_fee_rate=0.01)
    r = one(bars, {3: go("LONG", stop=600)}, costs=c, equity=1_000.0, force_contracts=30,
            margin=MarginModel(0.2, 0.2, 0.66))  # 3x long
    t = r.trades[0]
    assert t.exit_reason == "LIQUIDATION" and r.liquidations == 1
    assert t.net == pytest.approx(-900 - 0.01 * 2_100)


def test_stop_nearer_than_liquidation_is_filled_first():
    bars = flat(8)
    put(bars, 5, l=700)
    # At the 950 stop the ratio is 380/900 = 0.42; at the 700 low it would be 280/400 = 0.70.
    r = one(bars, {3: go("LONG", stop=950)}, equity=1_000.0, force_contracts=20, margin=MarginModel(0.2, 0.2, 0.66))
    assert r.trades[0].exit_reason == "STOP" and r.liquidations == 0


def test_margin_increase_can_liquidate_without_a_price_move():
    r = one(flat(10), {3: go("LONG", stop=600)}, equity=1_000.0, force_contracts=20,
            margin=MarginModel(0.2, 0.2, 0.66), margin_changes=[(T0 + 6 * HOUR, MarginModel(0.4, 0.4, 0.66))])
    t = r.trades[0]
    assert (t.exit_reason, t.closed) == ("LIQUIDATION", T0 + 6 * HOUR)


def test_unhealthy_data_gives_no_signal():
    bars = flat(40)
    del bars[10]
    r = one(bars, {12: go("LONG", stop=950), 38: go("LONG", stop=950)})
    assert r.blocks["UNHEALTHY_DATA"] == 1
    assert [t.opened for t in r.trades] == [T0 + 38 * HOUR]


def test_missing_latest_candle_gives_no_signal():
    bars = flat(20)
    del bars[11]
    assert one(bars, {12: go("LONG", stop=950)}).blocks["UNHEALTHY_DATA"] == 1


def test_signal_before_the_weekly_closure_waits_for_the_reopening():
    closed = 4 * 24 + 22
    bars = flat(130)
    del bars[closed]
    r = one(bars, {closed: go("LONG", stop=950)})
    assert r.trades[0].opened == T0 + (closed + 1) * HOUR


def test_engine_outage_delays_signals_but_exchange_stops_still_work():
    bars = flat(12)
    put(bars, 6, l=940)
    out = [Outage(T0 + 5 * HOUR, T0 + 9 * HOUR)]
    r = one(bars, {3: go("LONG", stop=950), 5: go("EXIT")}, outages=out)
    assert (r.trades[0].exit, r.trades[0].exit_reason) == (950, "STOP")


def test_exchange_outage_leaves_the_position_without_its_stop():
    bars = flat(12)
    for i in range(6, 12):
        put(bars, i, o=900, c=900)
    out = [Outage(T0 + 5 * HOUR, T0 + 9 * HOUR, stops_work=False)]
    t = one(bars, {3: go("LONG", stop=950)}, outages=out).trades[0]
    assert (t.closed, t.exit, t.exit_reason) == (T0 + 9 * HOUR, 900, "STOP_GAP")


def test_daily_loss_limit_blocks_new_entries():
    bars = flat(30)
    put(bars, 4, o=850, c=850)  # a gap that loses far more than planned
    r = one(bars, {3: go("LONG", stop=980), 8: go("LONG", stop=950)})
    assert r.blocks["DAILY_LOSS_LIMIT"] == 1 and len(r.trades) == 1


def test_drawdown_halt_closes_everything_and_stops():
    bars = flat(60)
    for i in range(6, 60):
        put(bars, i, o=800, c=800)
    r = one(bars, {3: go("LONG", stop=600), 50: go("LONG", stop=700)}, force_contracts=60)
    assert r.halted == T0 + 7 * HOUR
    assert [t.exit_reason for t in r.trades] == ["HALT"]


def test_same_direction_btc_and_eth_share_the_risk_budget():
    eth = market(flat(8))
    btc = market(flat(8, 50_000.0), spec=BTC)
    r = run([(eth, Script({3: go("LONG", stop=950)})), (btc, Script({4: go("LONG", stop=49_000)}))], EQ)
    assert r.blocks["SAME_DIRECTION_RISK_USED"] == 1
    assert [t.underlying for t in r.trades] == ["ETH"]


def test_direction_filter_tests_longs_and_shorts_separately():
    plan = {3: go("LONG", stop=950), 5: go("EXIT"), 7: go("SHORT", stop=1_050)}
    assert [t.direction for t in one(flat(10), plan, directions=(-1,)).trades] == [-1]


def test_strategy_sees_only_closed_candles():
    s = Script({}, timeframe=4 * HOUR)
    run([(market(flat(13)), s)], EQ)
    assert [c.now for c in s.seen] == [T0 + 4 * HOUR, T0 + 8 * HOUR, T0 + 12 * HOUR]
    for c in s.seen:
        assert all(b.start + 4 * HOUR <= c.now for b in c.bars)


def test_every_signal_keeps_its_reason_and_counter_argument():
    r = one(flat(6), {3: go("LONG", stop=950)}, equity=200.0)
    s = r.signals[0]
    assert (s.time, s.action, s.reason, s.against, s.blocked) == (
        T0 + 3 * HOUR, "LONG", "test", "test", "SMALLEST_CONTRACT_EXCEEDS_RISK")


def test_a_decision_without_a_stop_is_refused():
    assert one(flat(6), {3: go("LONG")}).blocks["INVALID_STOP"] == 1
