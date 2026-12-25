import pytest

from cryptonian.margin import Leg, MarginModel, liquidation_price, margin_ratio
from tests.specs import BTC, ETH, XLM


def model(rate, close_out=1.0):
    return MarginModel(long_rate=rate, short_rate=rate, close_out_ratio=close_out)


def test_coinbase_example_short_xlm_crosses_100_percent():
    # help.coinbase.com margin page: 10,000 cash, short 75 contracts at 0.197,
    # 5,600 maintenance, price 0.210 -> loss 4,875, funds 5,125, ratio 109%.
    equity = 10_000 + XLM.pnl(-1, 75, 0.197, 0.210)
    assert equity == pytest.approx(5_125)
    assert margin_ratio(5_600, equity) == pytest.approx(1.0927, abs=1e-4)


def test_coinbase_example_overnight_rate_change_alone_liquidates():
    assert margin_ratio(8_200, 10_000) == pytest.approx(0.82)
    assert margin_ratio(10_684, 10_000) == pytest.approx(1.0684)


def test_no_equity_left_is_infinitely_bad():
    assert margin_ratio(100, 0) == float("inf")
    assert margin_ratio(0, -5) == 0


@pytest.mark.parametrize("lev,rate,want_rise", [(2, 0.256625, 0.080), (1, 0.256625, 0.440),
                                                 (2, 0.303625, 0.027), (1, 0.303625, 0.370)])
def test_short_liquidation_distance_with_66_percent_close_out(lev, rate, want_rise):
    # Hand solution: rate*Q*x = 0.66*(E + Q*(p - x)) -> x = 0.66*(E + Q*p) / (Q*(rate + 0.66))
    p, n = 1_000.0, 10  # 10 ETH contracts = 1 ETH = 1,000 notional
    liq = liquidation_price(ETH, -1, n, p, equity=1_000 / lev, model=model(rate, 0.66))
    assert liq / p - 1 == pytest.approx(want_rise, abs=0.001)


def test_long_with_equity_above_notional_cannot_be_liquidated():
    assert liquidation_price(BTC, +1, 1, 50_000, equity=600, model=model(0.25)) is None


def test_long_liquidation_price_is_where_the_ratio_hits_the_trigger():
    m = model(0.25, 0.66)
    liq = liquidation_price(BTC, +1, 10, 50_000, equity=2_500, model=m)
    assert 25_000 < liq < 50_000
    eq = 2_500 + BTC.pnl(+1, 10, 50_000, liq)
    assert 0.25 * BTC.notional(liq, 10) / eq == pytest.approx(0.66)


def test_losses_elsewhere_count_through_other_maintenance():
    m = model(0.25, 0.66)
    alone = liquidation_price(BTC, +1, 10, 50_000, equity=2_500, model=m)
    shared = liquidation_price(BTC, +1, 10, 50_000, equity=2_500, model=m, other_maintenance=300)
    assert shared > alone


def test_account_maintenance_uses_the_rate_for_each_side():
    m = MarginModel(long_rate=0.2, short_rate=0.3, close_out_ratio=0.66)
    legs = [Leg(BTC, +1, 1, 50_000, m), Leg(ETH, -1, 1, 1_000, m)]
    assert sum(leg.maintenance() for leg in legs) == pytest.approx(100 + 30)


def test_stressed_model_can_ask_for_more_than_the_full_notional():
    # Coinbase already asks for more than 100% on some short positions in smaller coins.
    s = model(0.8).stressed(1.5)
    assert s.short_rate == pytest.approx(1.2)
    liq = liquidation_price(ETH, -1, 10, 1_000.0, equity=3_000, model=MarginModel(1.4, 1.4, 0.66))
    # 1.4x = 0.66 * (3,000 + 1,000 - x)  ->  x = 2,640 / 2.06
    assert liq == pytest.approx(1_281.55, abs=0.01)
