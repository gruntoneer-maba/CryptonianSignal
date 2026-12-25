"""Helpers for backtester tests: hand-made candles and strategies that follow a script."""
from cryptonian.backtest import Market
from cryptonian.bars import HOUR, Bar
from cryptonian.costs import CostModel
from cryptonian.funding import ConstantFunding
from cryptonian.margin import MarginModel
from cryptonian.strategy import Decision, stand_aside
from tests.specs import BTC, ETH

T0 = 1_767_571_200  # Monday 2026-01-05 00:00 UTC
FREE = CostModel(0, 0, 0, 0, 0, 0)
MARGIN = MarginModel(0.25, 0.30, 0.66)


def flat(n, price=1_000.0):
    return [Bar(T0 + i * HOUR, price, price, price, price, 10.0) for i in range(n)]


def put(bars, i, o=None, h=None, l=None, c=None):
    b = bars[i]
    o, c = o or b.open, c or b.close
    bars[i] = Bar(b.start, o, max(h or o, o, c), min(l or o, o, c), c, 10.0)


def market(bars, spec=ETH, costs=FREE, funding=0.0, margin=MARGIN, **kw):
    return Market(spec=spec, bars=bars, costs=costs, funding=ConstantFunding(funding), margin=margin,
                  label="TEST", **kw)


class Script:
    """Decides from a dict of {hour number: Decision}."""
    name, timeframe, lookback, params = "script", HOUR, 3, {}

    def __init__(self, plan, timeframe=HOUR):
        self.plan, self.timeframe, self.seen = plan, timeframe, []

    def decide(self, ctx):
        self.seen.append(ctx)
        return self.plan.get((ctx.now - T0) // HOUR, stand_aside("no plan"))


def go(action, stop=None, target=None):
    return Decision(action, stop=stop, target=target, reason="test", against="test")


__all__ = ["BTC", "ETH", "T0", "FREE", "MARGIN", "flat", "put", "market", "Script", "go"]
