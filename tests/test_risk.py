import pytest

from cryptonian.contracts import ContractSpec
from cryptonian.costs import CostModel
from cryptonian.margin import MarginModel
from cryptonian.risk import LossGuard, OpenRisk, RiskLimits, size_position
from tests.specs import BTC, ETH

FREE = CostModel(fee_rate=0, fee_per_contract=0, half_spread_bps=0, slippage_bps=0, stop_slippage_bps=0, liquidation_fee_rate=0)
M = MarginModel(0.25, 0.30, 0.66)
L = RiskLimits()
FULL_GAP = RiskLimits(gap_share=1.0)  # for tests of the other limits, which the gap limit would hide
DAY = 86_400


def size(**kw):
    a = dict(spec=ETH, direction=+1, entry=1_600.0, stop=1_500.0, equity=10_000.0, open_risks=[],
             costs=FREE, margin=M, limits=L)
    a.update(kw)
    return size_position(**a)


def test_contracts_come_from_equity_and_stop_distance():
    r = size()  # 0.25% of 10,000 = 25; one ETH contract loses 10 -> 2 contracts
    assert (r.contracts, r.blocks) == (2, [])
    assert r.loss_if_stopped == pytest.approx(20)
    assert r.effective_leverage == pytest.approx(0.032)


def test_costs_are_part_of_the_risk():
    c = CostModel(fee_rate=0, fee_per_contract=1.5, half_spread_bps=0, slippage_bps=0, stop_slippage_bps=0, liquidation_fee_rate=0)
    r = size(costs=c)  # 10 + 1.5 + 1.5 = 13 per contract
    assert r.contracts == 1
    assert r.loss_if_stopped == pytest.approx(13)


def test_blocks_when_the_smallest_contract_risks_too_much():
    r = size(equity=2_000.0)
    assert r.contracts == 0
    assert "SMALLEST_CONTRACT_EXCEEDS_RISK" in r.blocks


def test_leverage_cap_reduces_size():
    # tight stop would allow 50 contracts (8,000 notional); 0.33x of 10,000 allows 20 (3,200)
    r = size(stop=1_595.0, limits=FULL_GAP)
    assert r.contracts == 20
    assert r.effective_leverage <= 0.33


def test_leverage_cap_counts_positions_already_open():
    held = [OpenRisk("BTC", -1, risk=0.0, notional=3_200.0, maintenance=960.0)]
    r = size(open_risks=held)
    assert r.contracts == 0 and "LEVERAGE_CAP" in r.blocks


def test_btc_and_eth_in_the_same_direction_share_one_risk_budget():
    held = [OpenRisk("BTC", +1, risk=18.0, notional=500.0, maintenance=125.0)]
    r = size(open_risks=held)  # only 7 of 25 left, one ETH contract needs 10
    assert r.contracts == 0 and "SAME_DIRECTION_RISK_USED" in r.blocks


def test_every_coin_shares_the_one_direction_budget():
    held = [OpenRisk("ZEC", -1, risk=9.0, notional=800.0, maintenance=700.0),
            OpenRisk("SOL", -1, risk=9.0, notional=300.0, maintenance=170.0)]
    r = size(direction=-1, stop=1_700.0, open_risks=held)
    assert r.contracts == 0 and "SAME_DIRECTION_RISK_USED" in r.blocks


def test_opposite_direction_does_not_use_the_budget():
    held = [OpenRisk("BTC", -1, risk=18.0, notional=500.0, maintenance=150.0)]
    assert size(open_risks=held).contracts == 2


def test_existing_position_in_the_same_contract_blocks_averaging():
    held = [OpenRisk("ETH", +1, risk=1.0, notional=160.0, maintenance=40.0)]
    r = size(open_risks=held)
    assert r.contracts == 0 and "ALREADY_IN_POSITION" in r.blocks


@pytest.mark.parametrize("direction,stop", [(+1, 1_600.0), (+1, 1_700.0), (-1, 1_500.0), (+1, 0.0)])
def test_stop_on_the_wrong_side_is_blocked(direction, stop):
    r = size(direction=direction, stop=stop)
    assert r.contracts == 0 and "INVALID_STOP" in r.blocks


def test_blocks_when_liquidation_is_not_well_beyond_the_stop():
    # Harsh broker: close-out at 15%. Stressed maintenance on the open BTC leg is 3,000 of 20,000,
    # which already sits on the trigger, so any new position could be liquidated at once.
    harsh = MarginModel(0.9, 0.9, close_out_ratio=0.15)
    held = [OpenRisk("BTC", +1, risk=0.0, notional=3_000.0, maintenance=2_700.0)]
    r = size(direction=-1, stop=1_700.0, equity=20_000.0, margin=harsh, open_risks=held)
    assert r.contracts == 0 and "LIQUIDATION_TOO_CLOSE" in r.blocks


def test_owner_limits_keep_liquidation_far_away_even_with_margin_at_full_notional():
    full = MarginModel(1.0, 1.0, 0.66)
    r = size(direction=-1, stop=1_605.0, margin=full, limits=FULL_GAP)
    assert r.effective_leverage == pytest.approx(0.32)
    assert r.liquidation > 1_600 * 1.5


def test_limits_cannot_be_configured_above_the_hard_caps():
    for bad in (dict(risk_per_trade=0.006), dict(max_leverage=0.5), dict(daily_loss=0.02),
                dict(weekly_loss=0.05), dict(max_drawdown=0.2), dict(gap_share=1.1), dict(risk_per_trade=0)):
        with pytest.raises(ValueError):
            RiskLimits(**bad)


def test_daily_loss_limit_starts_a_24_hour_cooldown():
    g = LossGuard(L, 10_000, start=0)
    assert g.update(3_600, 9_901) is None
    assert g.update(7_200, 9_900) == "DAILY_LOSS_LIMIT"
    assert g.blocked(7_200 + DAY - 1) == "DAILY_LOSS_LIMIT"
    assert g.blocked(7_200 + DAY) is None


def test_weekly_loss_limit_adds_up_small_daily_losses():
    g = LossGuard(L, 10_000, start=4 * DAY)  # 1970-01-05 was a Monday
    seen = [g.update(4 * DAY + d * DAY + 3_600, 10_000 - 80 * (d + 1)) for d in range(4)]
    assert seen == [None, None, None, "WEEKLY_LOSS_LIMIT"]
    assert g.blocked(4 * DAY + 9 * DAY) == "WEEKLY_LOSS_LIMIT"


def test_ten_percent_drawdown_from_the_peak_halts_for_good():
    g = LossGuard(L, 10_000, start=0)
    g.update(3_600, 12_000)
    assert g.update(40 * DAY, 10_800) == "DRAWDOWN_HALT"
    assert g.blocked(4_000 * DAY) == "DRAWDOWN_HALT"


def test_a_second_daily_loss_after_the_first_cooldown_is_also_caught():
    g = LossGuard(L, 10_000, start=0)
    assert g.update(3_600, 9_890) == "DAILY_LOSS_LIMIT"
    g.update(10 * DAY, 9_890)  # nothing asked blocked() in between
    assert g.update(10 * DAY + 3_600, 9_780) == "DAILY_LOSS_LIMIT"
    assert g.blocked(10 * DAY + 7_200) == "DAILY_LOSS_LIMIT"


SOL = ContractSpec("SLP-20DEC30-CDE", "SOL", 5.0, 0.01)


def test_smaller_coins_get_less_leverage_because_they_gap_further():
    # A 50% gap may cost at most 8% at entry, so 1,600 of notional on 10,000: 3 x 500.
    r = size(spec=SOL, entry=100.0, stop=99.5)
    assert r.contracts == 3 and r.effective_leverage == pytest.approx(0.15)


def test_a_new_position_leaves_room_for_prices_to_move_before_the_gap_limit():
    # Open positions grow with the price. Filling the 10% limit at entry would break it an hour later.
    r = size(spec=SOL, entry=100.0, stop=99.5)
    assert r.contracts * SOL.notional(100.0) * 0.5 <= 0.8 * 0.10 * 10_000


def test_gap_allowance_is_shared_by_all_open_positions():
    held = [OpenRisk("BTC", -1, risk=0.0, notional=1_800.0, maintenance=450.0)]  # 30% gap = 540 of 800
    r = size(spec=SOL, entry=100.0, stop=99.5, open_risks=held)
    assert r.contracts == 1  # 260 left / 50% = 500 of notional
    held = [OpenRisk("ZEC", -1, risk=0.0, notional=1_900.0, maintenance=900.0)]
    assert size(spec=SOL, entry=100.0, stop=99.5, open_risks=held).blocks == ["GAP_ALLOWANCE_USED"]


def test_gold_has_its_own_risk_budget_but_shares_the_leverage_cap():
    gold = ContractSpec("PAU-20DEC30-CDE", "PAXG", 0.1, 0.1)
    held = [OpenRisk("BTC", +1, risk=24.0, notional=2_900.0, maintenance=700.0)]
    kw = dict(spec=gold, entry=1_000.0, stop=990.0, equity=10_000.0, limits=FULL_GAP)
    assert size(open_risks=held, **kw).contracts == 4   # 400 of leverage left, not 24 of 25 risk used
    assert size(open_risks=[], **kw).contracts == 25
