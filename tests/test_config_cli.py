import json

import pytest

from cryptonian import cli
from cryptonian.bars import HOUR, Bar
from cryptonian.config import build_market, costs_for, load, proxy_terms
from cryptonian.health import check_series
from cryptonian.store import Store
from cryptonian.contracts import CONTRACTS
from tests.sim import T0


def test_local_settings_override_defaults_and_unknown_names_are_refused(tmp_path):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"BTC": {"fee_per_contract": 0.4}, "close_out_ratio": 1.0}))
    c = load(f)
    assert c["BTC"]["fee_per_contract"] == 0.4 and c["close_out_ratio"] == 1.0
    assert c["ETH"] == load(None)["ETH"]
    f.write_text(json.dumps({"BTC": {"fee_per_kontract": 0.4}}))
    with pytest.raises(ValueError):
        load(f)


def test_a_promotional_fee_is_never_used_for_costs(tmp_path):
    f = tmp_path / "c.json"
    f.write_text(json.dumps({"BTC": {"promo_fee_rate": 0.0, "fee_rate": 0.0005}}))
    store = Store(tmp_path / "d.sqlite")
    store.save_candles("BIP-20DEC30-CDE", [Bar(T0, 50_000, 50_000, 50_000, 50_000, 1)], 0)
    m = build_market(store, "BTC", "NATIVE", load(f))
    assert m.costs.fee(CONTRACTS["BTC"], 1, 50_000) == pytest.approx(0.25 + 0.12)


def test_native_and_proxy_data_are_labelled_and_never_mixed(tmp_path):
    store = Store(tmp_path / "d.sqlite")
    store.save_candles("BIP-20DEC30-CDE", [Bar(T0, 5, 5, 5, 5, 1)], 0)
    store.save_candles("BTC-USD", [Bar(T0 + i * HOUR, 7, 7, 7, 7, 1) for i in range(120)], 0)
    native, proxy = (build_market(store, "BTC", k, load(None)) for k in ("NATIVE", "PROXY"))
    assert "NATIVE" in native.label and [b.close for b in native.bars] == [5]
    assert "PROXY" in proxy.label and {b.close for b in proxy.bars} == {7}
    assert len(proxy.bars) == 119  # the Friday closure hour is removed, as the future would not trade
    with pytest.raises(ValueError):
        build_market(store, "BTC", "MIXED", load(None))


def test_size_command_blocks_a_small_account_and_explains(capsys):
    code = cli.main(["size", "--contract", "ETH", "--direction", "short", "--entry", "2000", "--stop", "2100",
                     "--equity-eur", "300", "--eurusd", "1.1"])
    out = capsys.readouterr().out
    assert code == 1 and "BLOCKED" in out and "SMALLEST_CONTRACT_EXCEEDS_RISK" in out


def test_size_command_shows_loss_leverage_and_liquidation(capsys):
    code = cli.main(["size", "--contract", "ETH", "--direction", "long", "--entry", "2000", "--stop", "1900",
                     "--equity-eur", "20000", "--eurusd", "1.0"])
    out = capsys.readouterr().out
    assert code == 0
    for word in ("Contracts", "Loss if stopped", "Effective leverage", "Liquidation", "ASSUMED"):
        assert word in out


def test_status_command_exits_with_an_error_when_nothing_is_recorded(tmp_path, capsys):
    assert cli.main(["--db", str(tmp_path / "x.sqlite"), "status"]) == 1
    assert "NEVER RECORDED" in capsys.readouterr().out


def test_coin_flip_run_reconciles_and_is_labelled_as_plumbing(tmp_path, capsys):
    db = tmp_path / "x.sqlite"
    store = Store(db)
    bars = []
    for i in range(24 * 60):
        p = 2_000 + 40 * ((i // 7) % 5)
        bars.append(Bar(T0 + i * HOUR, p, p * 1.004, p * 0.996, p, 10))
    from cryptonian.sessions import in_weekly_closure
    store.save_candles("ETP-20DEC30-CDE", [b for b in bars if not in_weekly_closure(b.start)], 0)
    code = cli.main(["--db", str(db), "smoke", "--contract", "ETH", "--data", "NATIVE", "--equity", "50000", "--seeds", "2"])
    out = capsys.readouterr().out
    assert code == 0 and "PLUMBING" in out and "accounts reconcile" in out


def test_old_proxy_prices_carry_todays_costs_in_proportion():
    # At 50,000 a BTC contract pays 0.05% + 0.12/500 = 7.4 bps a side. At 500 the contract would be
    # worth 5 dollars, and a fixed 0.12 would wrongly cost 245 bps.
    spec, costs = proxy_terms(CONTRACTS["BTC"], costs_for("BTC", load(None)), reference_price=50_000)
    for price in (500, 50_000):
        assert costs.fee(spec, 1, price) / spec.notional(price) == pytest.approx(0.00074)
    # spread 2 + slippage 1 + half of a 5-dollar tick at 50,000 (0.5 bps) = 3.5 bps
    assert costs.fill(spec, +1, 500.0) == pytest.approx(500 * 1.00035, abs=1e-3)


@pytest.mark.parametrize("coin,then,now", [("PEPE", 0.001, 0.004), ("XLM", 0.05, 0.12), ("DOGE", 0.05, 0.05)])
def test_cheap_coins_are_not_charged_for_a_tick_that_is_too_coarse(coin, then, now):
    # A proxy tick of 0.0001 would be 10% of the price of 1,000 PEPE, and is paid on every fill.
    spec, costs = proxy_terms(CONTRACTS[coin], costs_for(coin, load(None)), reference_price=now)
    expected = (costs.half_spread_bps + costs.slippage_bps) / 10_000
    assert costs.fill(spec, +1, then) / then - 1 == pytest.approx(expected, rel=0.02)


def test_proxy_market_uses_the_latest_contract_price_as_reference(tmp_path):
    store = Store(tmp_path / "d.sqlite")
    store.save_candles("BTC-USD", [Bar(T0 + i * HOUR, 500, 500, 500, 500, 1) for i in range(5)], 0)
    with pytest.raises(ValueError):
        build_market(store, "BTC", "PROXY", load(None))
    store.save_candles("BIP-20DEC30-CDE", [Bar(T0, 50_000, 50_000, 50_000, 50_000, 1)], 0)
    m = build_market(store, "BTC", "PROXY", load(None))
    assert m.costs.fee(m.spec, 1, 500) / m.spec.notional(500) == pytest.approx(0.00074)


def test_known_misprints_are_left_out_of_the_proxy_and_show_up_as_gaps(tmp_path):
    store, bad = Store(tmp_path / "d.sqlite"), 1_492_297_200  # BTC-USD, 2017-04-15 23:00 UTC
    store.save_candles("BTC-USD", [Bar(bad + i * HOUR, 9, 9, 9, 9, 1) for i in range(-3, 4)], 0)
    store.save_candles("BIP-20DEC30-CDE", [Bar(T0, 50_000, 50_000, 50_000, 50_000, 1)], 0)
    m = build_market(store, "BTC", "PROXY", load(None))
    assert bad not in [b.start for b in m.bars] and len(m.bars) == 6
    assert "GAP" in [i.code for i in check_series(m.bars, HOUR)]


def test_fetch_gets_the_whole_history_even_after_the_recorder_saved_recent_candles(tmp_path, monkeypatch, capsys):
    from tests.fakes import FakeCoinbase
    from cryptonian.coinbase import CoinbasePublic
    fake = FakeCoinbase(now=cli.PROXY_START + 900 * HOUR)
    monkeypatch.setattr(cli, "NATIVE_START", cli.PROXY_START)
    monkeypatch.setattr(cli, "CoinbasePublic", lambda: CoinbasePublic(fake, lambda: fake.now, lambda s: None))
    monkeypatch.setattr(cli.time, "time", lambda: fake.now)
    db = tmp_path / "d.sqlite"
    Store(db).save_candles("BTC-USD", [Bar(cli.PROXY_START + 899 * HOUR, 1, 1, 1, 1, 1)], 0)
    assert cli.main(["--db", str(db), "fetch", "BTC"]) == 0
    assert len(Store(db).candles("BTC-USD")) == 900
    before = len(fake.calls)
    assert cli.main(["--db", str(db), "fetch", "BTC"]) == 0
    assert len(fake.calls) - before == 2  # the second run only asks for the last two days
