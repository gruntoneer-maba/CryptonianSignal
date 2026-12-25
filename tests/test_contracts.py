import pytest

from tests.specs import BTC, ETH


def test_notional_is_contracts_times_size_times_price():
    assert BTC.notional(100_000, 3) == pytest.approx(3_000)
    assert ETH.notional(1_600, 1) == pytest.approx(160)


def test_one_tick_is_worth_five_cents_on_both_contracts():
    assert BTC.pnl(+1, 1, 50_000, 50_005) == pytest.approx(0.05)
    assert ETH.pnl(+1, 1, 1_600, 1_600.5) == pytest.approx(0.05)


def test_short_profits_when_price_falls():
    assert ETH.pnl(-1, 2, 1_600, 1_500) == pytest.approx(20)


def test_coinbase_example_long_one_nano_btc_gross_pnl():
    # help.coinbase.com "US Perpetual-Style Futures Examples": buy 100,000, sell 101,000.
    assert BTC.pnl(+1, 1, 100_000, 101_000) == pytest.approx(10)


@pytest.mark.parametrize("price,how,want", [
    (50_002, "down", 50_000), (50_002, "up", 50_005), (50_003, "nearest", 50_005),
    (50_005, "up", 50_005), (50_005.0000000001, "up", 50_005),
])
def test_btc_prices_round_to_five_dollar_ticks(price, how, want):
    assert BTC.round_price(price, how) == want


def test_small_tick_rounding_has_no_float_dust():
    assert ETH.round_price(1600.3, "up") == 1600.5


def test_fractional_contracts_are_refused():
    with pytest.raises(ValueError):
        BTC.notional(50_000, 1.5)
