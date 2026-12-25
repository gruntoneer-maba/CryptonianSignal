import random

from cryptonian.backtest import run
from cryptonian.bars import HOUR, Bar
from cryptonian.benchmarks import SimpleTrend
from cryptonian.causality import find_lookahead
from cryptonian.strategy import Decision, stand_aside
from tests.sim import T0, market


def walk(n, seed=1):
    rnd, p, out = random.Random(seed), 1_000.0, []
    for i in range(n):
        c = p * (1 + rnd.gauss(0, 0.01))
        out.append(Bar(T0 + i * HOUR, p, max(p, c) * 1.002, min(p, c) * 0.998, c, 10.0))
        p = c
    return out


BARS = walk(800)


def honest(bars):
    return run([(market(bars, closures=False), SimpleTrend(timeframe=4 * HOUR, window=20, atr_window=10, stop_atr=3))], 50_000)


class Peeker:
    """Cheats: looks up tomorrow's close in the full data set it was given."""
    name, timeframe, lookback, params = "peeker", 4 * HOUR, 2, {}

    def __init__(self, bars):
        self.close = {b.start: b.close for b in bars}

    def decide(self, ctx):
        future, last = self.close.get(ctx.now + 24 * HOUR), ctx.bars[-1].close
        if ctx.position or future is None or future < last:
            return stand_aside("wait")
        return Decision("LONG", stop=last * 0.95, target=None, reason="peek", against="cheating")


def test_changing_or_removing_the_future_leaves_past_signals_and_trades_untouched():
    assert len(honest(BARS).signals) > 5
    assert find_lookahead(honest, BARS, cuts=25) == []


def test_the_check_catches_a_strategy_that_peeks():
    assert find_lookahead(lambda b: run([(market(b, closures=False), Peeker(b))], 50_000), BARS, cuts=25)


def test_the_same_data_always_gives_the_same_signals():
    a, b = honest(BARS), honest(BARS)
    assert a.signals == b.signals and a.trades == b.trades
