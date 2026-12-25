import pytest

from cryptonian.costs import CostModel
from tests.specs import BTC, ETH

C = CostModel(fee_rate=0.0005, fee_per_contract=0.12, half_spread_bps=2, slippage_bps=1, stop_slippage_bps=10,
              liquidation_fee_rate=0.001)


def test_fee_is_a_percentage_plus_a_fixed_amount_per_contract():
    # Coinbase's order form describes the fee this way. 0.05% of 160 is 0.08, plus 0.12.
    assert C.fee(ETH, 1, 1_600) == pytest.approx(0.20)
    assert C.fee(BTC, 2, 100_000) == pytest.approx(2 * (0.50 + 0.12))


def test_market_buy_pays_up_and_rounds_against_you():
    assert C.fill(BTC, +1, 50_000) == 50_015   # 3 bps = 15
    assert C.fill(BTC, -1, 50_000) == 49_985
    assert C.fill(ETH, +1, 1_600) == 1_600.5   # 0.48 rounds up to the next tick


def test_stop_fills_slip_further_than_market_fills():
    assert C.fill(BTC, -1, 50_000, stop=True) == 49_940  # 12 bps


def test_doubled_costs_double_every_component():
    d = C.scaled(2)
    assert d.fee(ETH, 1, 1_600) == pytest.approx(0.40)
    assert d.fill(BTC, +1, 50_000) == 50_030
    assert d.liquidation_fee(BTC, 1, 50_000) == pytest.approx(1)
