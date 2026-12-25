import json

import pytest

from cryptonian import cli
from cryptonian.bars import HOUR, Bar
from cryptonian.config import build_market, load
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
