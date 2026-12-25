import pytest

from cryptonian.backtest import run
from cryptonian.contracts import ContractSpec
from cryptonian.stress import SpikedFunding, gap_table
from cryptonian.funding import ConstantFunding
from cryptonian.bars import HOUR
from cryptonian.margin import MarginModel
from tests.sim import BTC, MARGIN, T0, Script, flat, go, market


def held(force, equity=10_000.0, margin=MARGIN):
    return run([(market(flat(8), margin=margin), Script({3: go("LONG", stop=950)}))], equity, force_contracts=force)


def test_gap_loss_is_leverage_times_gap():
    # 30 contracts x 0.1 x 1,000 = 3,000 notional on 10,000 equity = 0.3x
    row = {g.gap: g for g in gap_table(held(30), (0.1, 0.2, 0.3))}
    assert row[0.3].worst_loss == pytest.approx(0.09)
    assert row[0.1].worst_loss == pytest.approx(0.03)
    assert row[0.3].liquidations == 0


def test_gap_at_high_leverage_liquidates_and_can_owe_money():
    row = gap_table(held(40, equity=1_000.0, margin=MarginModel(0.1, 0.1, 0.66)), (0.3,))[0]  # 4x
    assert row.liquidations > 0 and row.below_zero > 0


def test_gap_hits_every_open_position_against_its_direction():
    r = run([(market(flat(8)), Script({3: go("LONG", stop=950)})),
             (market(flat(8, 50_000.0), spec=BTC), Script({3: go("SHORT", stop=51_000)}))], 10_000.0, force_contracts=1)
    assert gap_table(r, (0.1,))[0].worst_loss == pytest.approx((10 + 50) / 10_000)


def test_funding_spike_costs_both_directions():
    f = SpikedFunding(ConstantFunding(0.0), T0, T0 + 5 * HOUR, 0.001)
    assert f.rate(T0 + HOUR, +1) == (0.001, "SPIKE")
    assert f.rate(T0 + HOUR, -1) == (-0.001, "SPIKE")
    assert f.rate(T0 + 6 * HOUR, +1) == (0.0, "ASSUMED")


def test_smaller_coins_are_stressed_with_a_larger_gap():
    sol = ContractSpec("SLP-20DEC30-CDE", "SOL", 1.0, 0.01)
    r = run([(market(flat(8), spec=sol), Script({3: go("LONG", stop=950)}))], 10_000.0, force_contracts=1)
    assert gap_table(r, (0.3,))[0].worst_loss == pytest.approx(0.05)  # 1,000 of notional x 50%
