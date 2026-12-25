import json

import pytest

from cryptonian import cli
from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.config import build_market, calibrate, load
from cryptonian.contracts import CONTRACTS, SPOT_PROXY
from cryptonian.store import Store
from cryptonian.universe import CoinStats, verdict
from tests.fakes import product
from tests.sim import T0

GOOD = CoinStats("SOL", contract_value=300.0, spread_bps=5.0, depth_usd=100_000.0, daily_volume_usd=20e6,
                 cost_share_of_risk=0.05, history_years=4.0, short_margin=0.56, samples=100)


@pytest.mark.parametrize("change,reason", [
    (dict(spread_bps=15.1), "SPREAD"), (dict(depth_usd=9_999.0), "DEPTH"),
    (dict(daily_volume_usd=0.99e6), "VOLUME"), (dict(cost_share_of_risk=0.16), "COST"),
    (dict(history_years=1.9), "HISTORY"), (dict(spread_bps=None), "NO_QUOTES"),
])
def test_each_liquidity_rule_can_fail_a_coin(change, reason):
    assert verdict(GOOD) == ([], True)
    failed, _ = verdict(GOOD._replace(**change))
    assert failed == [reason]


def test_shorts_are_not_tested_when_margin_exceeds_the_position():
    assert verdict(GOOD._replace(short_margin=1.0)) == ([], False)


def test_coins_quoted_per_thousand_use_a_scaled_spot_proxy(tmp_path):
    store = Store(tmp_path / "d.sqlite")
    store.save_candles("SHIB-USD", [Bar(T0 + i * HOUR, 0.000005, 0.000006, 0.000004, 0.000005, 1) for i in range(3)], 0)
    store.save_candles(CONTRACTS["SHIB"].product_id, [Bar(T0, 0.005, 0.005, 0.005, 0.005, 1)], 0)
    m = build_market(store, "SHIB", "PROXY", load(None))
    assert m.bars[0].high == pytest.approx(0.006) and m.bars[0].volume == 1
    native = build_market(store, "SHIB", "NATIVE", load(None))
    assert native.reference[0].close == pytest.approx(0.005)


def test_every_contract_has_a_proxy_and_settings():
    cfg = load(None)
    assert len(CONTRACTS) == 24 and "ZEC" in CONTRACTS
    for u, spec in CONTRACTS.items():
        assert spec.underlying == u and SPOT_PROXY[u] == u + "-USD" and cfg[u]["fee_rate"] > 0


def test_calibration_replaces_guesses_with_recorded_spread_and_margin(tmp_path):
    from cryptonian.coinbase import CoinbasePublic
    from tests.fakes import FakeCoinbase
    fake = FakeCoinbase()
    zec = CONTRACTS["ZEC"].product_id
    fake.products[zec] = product(zec, "100000", "1", "0.05", root="ZEC")
    store = Store(tmp_path / "d.sqlite")
    src = CoinbasePublic(transport=fake, clock=lambda: fake.now, sleep=lambda s: None)
    for _ in range(3):
        store.save_snapshot(src.snapshot(zec))
        fake.now += 60
    out = calibrate(store, minimum_samples=3)
    assert out == {"ZEC": {"half_spread_bps": pytest.approx(0.5), "margin_long": 0.2, "margin_short": 0.25}}
    assert calibrate(store, minimum_samples=4) == {}


def test_calibrate_command_keeps_the_owners_own_settings(tmp_path, capsys):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"BTC": {"fee_rate": 0.0007}}))
    assert cli.main(["--db", str(tmp_path / "d.sqlite"), "--config", str(f), "calibrate"]) == 0
    assert json.loads(f.read_text()) == {"BTC": {"fee_rate": 0.0007}}


def test_universe_command_lists_value_cost_and_smallest_account(tmp_path, capsys):
    from cryptonian.coinbase import CoinbasePublic
    from tests.fakes import FakeCoinbase
    db = tmp_path / "d.sqlite"
    store, spec = Store(db), CONTRACTS["ETH"]
    bars = [Bar(T0 + i * HOUR, 2_000, 2_020, 1_980, 2_000, 10_000) for i in range(24 * 40)]
    store.save_candles(spec.product_id, bars, 0)
    fake = FakeCoinbase(now=T0 + 40 * DAY)
    src = CoinbasePublic(transport=fake, clock=lambda: fake.now, sleep=lambda s: None)
    store.save_snapshot(src.snapshot(spec.product_id))
    assert cli.main(["--db", str(db), "universe", "--eurusd", "1.0"]) == 0
    row = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("ETH"))
    # 0.1 x 2,000 = 200 a contract; round-trip fee 2 x (0.05% x 200 + 0.12) = 0.44
    assert "200.00" in row and "0.44" in row and "HISTORY" in row


def test_history_counts_candles_that_exist_not_the_gap_between_them(tmp_path):
    from cryptonian.universe import measure
    store = Store(tmp_path / "d.sqlite")
    store.save_candles(CONTRACTS["XRP"].product_id, [Bar(T0, 1, 1, 1, 1, 1)], 0)
    year = 8_766
    ends = list(range(year)) + list(range(4 * year, 4 * year + year // 2))  # 1 year, 3 missing, half a year
    store.save_candles("XRP-USD", [Bar(i * HOUR, 1, 1, 1, 1, 1) for i in ends], 0)
    assert measure(store, "XRP", load(None)).history_years == pytest.approx(1.5)
