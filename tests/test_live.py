"""The live engine must be the backtester, seen from any moment in the past."""
from dataclasses import replace

import pytest

from cryptonian import rehearsal, selfcheck
from cryptonian.approved import APPROVED
from cryptonian.backtest import run
from cryptonian.bars import DAY, HOUR
from cryptonian.costs import CostModel
from cryptonian.funding import RecordedFunding
from cryptonian.live import Live, out_of_character, plan, trade_costs
from cryptonian.risk import RiskLimits
from cryptonian.strategies import GRIDS, variants
from cryptonian.strategy import Gate
from tests.sim import T0, Script, flat, go, market

PRICES = rehearsal.made_up_prices(("BTC", "ETH"), 90, 3, trend=0.3)


def pairs(name, until=None):
    strategy = next(variants(name))
    return [(market([b for b in bars if until is None or b.start < until], spec=rehearsal.CONTRACTS[c], closures=False), strategy)
            for c, bars in PRICES.items()]


@pytest.mark.parametrize("name", list(GRIDS))
def test_at_every_decision_the_live_signals_equal_the_backtest(name):
    whole = run(pairs(name), 50_000.0)
    start = PRICES["BTC"][0].start
    moments = sorted({s.time for s in whole.signals} | {start + 60 * DAY + 4 * HOUR * k for k in range(0, 120, 17)})
    assert len(whole.signals) >= 5
    for now in moments:
        live = Live(pairs(name, now), 50_000.0)
        live.run()
        assert live.now == now
        assert live.out.signals == [s for s in whole.signals if s.time <= now]
        # a trade that closes at this very moment may still wait for the next price
        assert [t for t in live.out.trades if t.closed < now] == [t for t in whole.trades if t.closed < now]


def test_a_signal_appears_as_soon_as_its_candle_has_closed_and_open_trades_stay_open():
    bars = flat(12)
    live = Live([(market(bars), Script({10: go("LONG", 990.0), 12: go("EXIT")}))], 50_000.0)
    r = live.run()
    assert [(s.action, s.time) for s in r.signals] == [("LONG", T0 + 10 * HOUR), ("EXIT", T0 + 12 * HOUR)]
    assert r.trades == [] and len(live.positions()) == 1 and live.positions()[0][2].direction == 1


def test_nothing_is_decided_between_two_candles_of_the_strategy():
    script = Script({9: go("LONG", 990.0)}, timeframe=4 * HOUR)
    assert Live([(market(flat(9)), script)], 50_000.0).run().signals == []


def test_the_gate_keeps_a_strategy_quiet_before_paper_trading_starts():
    s = Script({3: go("LONG", 990.0), 8: go("SHORT", 1_010.0)})
    r = Live([(market(flat(10)), Gate(s, T0 + 5 * HOUR, (1, -1), ()))], 50_000.0).run()
    assert [x.action for x in r.signals] == ["SHORT"]


def test_out_of_character_needs_enough_trades_and_a_clearly_worse_average():
    past = [1.5, -1.0, 0.5, -0.5, 2.0, -1.0] * 20
    assert not out_of_character([-1.0] * 9, past)
    assert out_of_character([-1.0] * 12, past)
    assert not out_of_character([1.5, -1.0, 0.5, -0.5, 2.0, -1.0] * 2, past)
    assert not out_of_character([-1.0] * 12, [])


def test_costs_count_both_sides_and_funding_can_be_received():
    m = replace(market(flat(2), costs=CostModel(0.001, 0.0, 5.0, 5.0, 5.0, 0.0)), funding=RecordedFunding({T0: 0.0001}, None))
    long, short = (trade_costs(m, d, 2, 1_000.0, 1_000.0 - d * 50, T0, 10) for d in (1, -1))
    fill, leave = 1_001.0, 949.0                       # 10 bps, then rounded to the 0.5 tick against you
    assert long.fees == pytest.approx(0.001 * 0.2 * (fill + leave))
    assert long.slippage == pytest.approx(0.2 * (1.0 + 1.0))
    assert long.funding == pytest.approx(0.2 * 1_000 * 0.0001 * 10) and short.funding == pytest.approx(-0.2)
    assert long.total == pytest.approx(long.fees + long.slippage + long.funding)


def test_a_plan_reports_reward_after_costs_only_when_there_is_a_target():
    m = market(flat(2))
    p = plan(m, 1, 1_000.0, 950.0, 1_100.0, 50_000.0, [], RiskLimits(), T0, 24)
    assert p.contracts == 25 and p.loss == pytest.approx(125.0) and p.reward_to_risk == pytest.approx(2.0)
    assert plan(m, 1, 1_000.0, 950.0, None, 50_000.0, [], RiskLimits(), T0, 24).reward_to_risk is None
    small = plan(m, 1, 1_000.0, 950.0, 1_100.0, 100.0, [], RiskLimits(), T0, 24)
    assert (small.contracts, small.blocked, small.costs.total) == (0, "SMALLEST_CONTRACT_EXCEEDS_RISK", 0)


def test_this_computer_gives_the_stored_fingerprint():
    r = selfcheck.check()
    assert r["same"] and r["signals"] > 50 and r["trades"] > 50


def test_no_strategy_is_approved():
    """Change this only together with a passed protocol and the owner's written go. See approved.py."""
    assert APPROVED == ()
