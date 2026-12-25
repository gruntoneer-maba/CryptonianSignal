import json

import pytest

from cryptonian import desk as d
from cryptonian.bars import DAY, HOUR
from cryptonian.desk import Desk, Refused
from cryptonian.margin import MarginModel
from cryptonian.risk import RiskLimits

NOW = 1_800_000_000 // DAY * DAY + 10 * HOUR


@pytest.fixture
def desk(tmp_path):
    return Desk(str(tmp_path / "s.sqlite"))


def trade(**kw):
    return {**dict(kind="taken", money="paper", coin="ETH", direction=1, contracts=1, entry=2_000.0, stop=1_950.0, signal="x"), **kw}


# settings
def test_tightening_a_limit_is_instant_and_loosening_takes_a_day(desk):
    desk.change("risk_per_trade", 0.001, NOW)
    assert desk.settings(NOW)["risk_per_trade"] == 0.001
    desk.change("risk_per_trade", 0.004, NOW)
    s = desk.settings(NOW + DAY - 1)
    assert s["risk_per_trade"] == 0.001 and s["pending"]["risk_per_trade"] == {"value": 0.004, "at": NOW + DAY}
    s = desk.settings(NOW + DAY)
    assert s["risk_per_trade"] == 0.004 and s["pending"] == {}
    assert desk.limits(NOW + DAY).risk_per_trade == 0.004


def test_tightening_cancels_a_waiting_change_and_asking_again_restarts_the_day(desk):
    desk.change("max_leverage", 0.1, NOW)
    desk.change("max_leverage", 0.3, NOW)
    desk.change("max_leverage", 0.2, NOW + HOUR)
    assert desk.settings(NOW + DAY)["max_leverage"] == 0.1
    assert desk.settings(NOW + DAY + HOUR)["max_leverage"] == 0.2
    desk.change("max_leverage", 0.3, NOW + 2 * DAY)
    desk.change("max_leverage", 0.05, NOW + 2 * DAY)
    assert desk.settings(NOW + 9 * DAY)["max_leverage"] == 0.05


@pytest.mark.parametrize("key,value", [("risk_per_trade", 0.0051), ("max_leverage", 0.34), ("daily_loss", 0.02), ("weekly_loss", 0.04),
                                       ("max_drawdown", 0.11), ("risk_per_trade", 0), ("risk_per_trade", -1), ("equity_eur", float("nan")),
                                       ("equity_eur", "5"), ("equity_eur", True), ("coins", []), ("coins", ["XYZ"]), ("nonsense", 1), ("demo", "yes")])
def test_hard_caps_and_bad_values_are_refused(desk, key, value):
    with pytest.raises(Refused):
        desk.change(key, value, NOW)


def test_the_first_account_size_counts_at_once_but_a_larger_one_waits(desk):
    desk.change("equity_eur", 1_000.0, NOW)
    desk.change("equity_eur", 5_000.0, NOW)
    assert desk.settings(NOW)["equity_eur"] == 1_000.0
    desk.change("equity_eur", 900.0, NOW)
    assert desk.settings(NOW + 2 * DAY)["equity_eur"] == 900.0


def test_switching_a_strategy_off_is_instant_and_on_again_takes_a_day(desk):
    desk.change("strategies_off", ["A-trend"], NOW)
    assert desk.settings(NOW)["strategies_off"] == ["A-trend"]
    desk.change("strategies_off", [], NOW)
    assert desk.settings(NOW)["strategies_off"] == ["A-trend"] and desk.settings(NOW + DAY)["strategies_off"] == []


# journal
def test_a_trade_is_written_closed_and_counted_in_euros(desk):
    id = d.add_entry(desk, trade(contracts=2), NOW, 1.25, 50_000.0, None)
    assert desk.entry(id)["flags"] == [] and d.result_eur(desk.entry(id)) is None
    d.close_entry(desk, id, 2_100.0, 1.0, 0.5, NOW + DAY, 1.25)
    assert d.result_eur(desk.entry(id)) == pytest.approx((0.2 * 100 - 1.5) / 1.25)
    with pytest.raises(Refused):
        d.close_entry(desk, id, 2_100.0, 1.0, 0.5, NOW, 1.25)


def test_a_real_result_changes_the_account_size_at_once(desk):
    desk.change("equity_eur", 1_000.0, NOW)
    id = d.add_entry(desk, trade(money="real"), NOW, 1.0, 1_000.0, None)
    d.close_entry(desk, id, 2_050.0, 0.0, 0.0, NOW, 1.0)
    assert desk.settings(NOW)["equity_eur"] == pytest.approx(1_005.0)


def test_broken_rules_are_flagged_without_being_asked(desk):
    flags = lambda **kw: desk.entry(d.add_entry(desk, trade(**kw), NOW, 1.0, kw.pop("equity", 10_000.0), None))["flags"]
    assert flags(signal=None) == ["NO_SIGNAL"]
    assert flags(coin="BTC", entry=50_000.0, stop=40_000.0) == ["OVER_RISK"]
    assert flags(coin="SOL", entry=1_000.0, stop=999.9) == ["OVER_LEVERAGE"]
    assert "AVERAGED_DOWN" in flags(entry=1_990.0)
    assert "AVERAGED_DOWN" not in flags(entry=2_010.0, stop=1_960.0)
    id = d.add_entry(desk, trade(coin="XRP", contracts=1, entry=2.0, stop=1.99), NOW, 1.0, 1e9, "DAILY_LOSS_LIMIT")
    assert desk.entry(id)["flags"] == ["DURING_COOLDOWN"]


def test_a_stop_may_be_tightened_but_widening_it_is_flagged(desk):
    id = d.add_entry(desk, trade(), NOW, 1.0, 50_000.0, None)
    d.move_stop(desk, id, 1_980.0)
    assert desk.entry(id)["flags"] == []
    d.move_stop(desk, id, 2_010.0)       # above the entry: locks in a profit
    assert desk.entry(id)["flags"] == []
    d.move_stop(desk, id, 1_900.0)
    d.move_stop(desk, id, 1_800.0)
    assert desk.entry(id)["flags"] == ["WIDENED_STOP"] and desk.entry(id)["first_stop"] == 1_950.0


@pytest.mark.parametrize("bad", [dict(coin="XYZ"), dict(direction=0), dict(contracts=0), dict(contracts=1.5), dict(entry=None), dict(entry="1"),
                                 dict(stop=2_100.0), dict(money="other"), dict(kind="other"), dict(entry=float("nan")), dict(contracts=True)])
def test_a_senseless_trade_is_refused(desk, bad):
    with pytest.raises(Refused):
        d.add_entry(desk, trade(**bad), NOW, 1.0, 50_000.0, None)
    assert desk.entries() == []


def test_paper_and_real_positions_are_counted_apart(desk):
    d.add_entry(desk, trade(), NOW, 1.0, None, None)
    d.add_entry(desk, trade(money="real", coin="BTC", entry=50_000.0, stop=49_000.0), NOW, 1.0, None, None)
    margins = {"ETH": MarginModel(0.2, 0.3), "BTC": MarginModel(0.1, 0.2)}
    paper, = d.open_risks(desk.entries(), margins, "paper")
    real, = d.open_risks(desk.entries(), margins, "real")
    assert (paper.underlying, paper.risk, paper.notional, paper.maintenance) == ("ETH", pytest.approx(5.0), pytest.approx(200.0), pytest.approx(40.0))
    assert (real.underlying, real.risk) == ("BTC", pytest.approx(10.0))


def lose(desk, amount, at):
    id = d.add_entry(desk, trade(money="real", contracts=1, entry=100_000.0, stop=1.0), at, 1.0, None, None)
    d.close_entry(desk, id, 100_000.0 - amount * 10, 0.0, 0.0, at + 60, 1.0)


def test_loss_limits_stop_the_owner_too(desk):
    check = lambda at, **kw: d.loss_guard(desk.entries(), 1_000.0, RiskLimits(), at, "real", **kw)
    assert check(NOW) == (None, 0)
    lose(desk, 5.0, NOW)
    assert check(NOW + 120)[0] is None
    lose(desk, 6.0, NOW + HOUR)
    assert check(NOW + 2 * HOUR) == ("DAILY_LOSS_LIMIT", NOW + HOUR + 60 + DAY)
    assert check(NOW + 2 * DAY)[0] is None
    lose(desk, 95.0, NOW + 2 * DAY)
    assert check(NOW + 90 * DAY) == ("DRAWDOWN_HALT", 0)
    review = NOW + 90 * DAY
    assert check(review + 60, reviewed=review) == ("REVIEWED", review + DAY)
    assert check(review + DAY, reviewed=review)[0] is None
    assert d.loss_guard(desk.entries(), 1_000.0, RiskLimits(), NOW + 90 * DAY, "paper") == (None, 0)


# alerts and signals
def test_an_alert_is_raised_once_even_after_a_restart(tmp_path):
    path = str(tmp_path / "s.sqlite")
    a = Desk(path)
    assert a.raise_alert("k", NOW, "t", "b") and not a.raise_alert("k", NOW + 5, "t", "b")
    a.close()
    b = Desk(path)
    assert not b.raise_alert("k", NOW + 9, "t2", "b2") and [x["title"] for x in b.recent_alerts()] == ["t"]
    b.mark_mailed("k")
    assert b.unmailed(0) == []


def test_a_signal_is_kept_as_it_was_first_shown(desk):
    assert desk.remember_signal("k", NOW, {"stop": 1}) and not desk.remember_signal("k", NOW, {"stop": 2})
    assert desk.signal("k") == {"stop": 1} and desk.signal("none") is None


# backup
def test_backup_and_restore_round_trip_on_a_new_phone(desk, tmp_path):
    desk.change("equity_eur", 1_000.0, NOW)
    desk.change("risk_per_trade", 0.001, NOW)
    desk.change("coins", ["ZEC"], NOW)
    d.add_entry(desk, trade(note="ă ț"), NOW, 1.0, 1_000.0, None)
    text = json.dumps(desk.dump())
    other = Desk(str(tmp_path / "other.sqlite"))
    d.add_entry(other, trade(), NOW, 1.0, None, None)
    other.load_dump(json.loads(text), NOW)
    assert other.entries() == desk.entries()
    assert {k: v for k, v in other.settings(NOW).items()} == desk.settings(NOW)


def test_a_restore_cannot_be_used_to_loosen_a_limit_at_once(desk):
    loose = desk.dump()
    loose["kv"]["set.risk_per_trade"] = 0.005
    desk.load_dump(loose, NOW)
    assert desk.settings(NOW)["risk_per_trade"] == 0.0025 and desk.settings(NOW + DAY)["risk_per_trade"] == 0.005


@pytest.mark.parametrize("bad", [None, [], {}, {"schema": 2, "kv": {}, "journal": []}, {"schema": 1, "kv": {}, "journal": [{"kind": "taken"}]}])
def test_a_bad_backup_changes_nothing(desk, bad):
    d.add_entry(desk, trade(), NOW, 1.0, None, None)
    with pytest.raises((Refused, KeyError)):
        desk.load_dump(bad, NOW)
    assert len(desk.entries()) == 1
