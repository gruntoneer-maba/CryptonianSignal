"""The Phase 2 strategies, on made-up prices only."""
from functools import lru_cache

import pytest

from cryptonian.backtest import run
from cryptonian.bars import DAY, HOUR, Bar, resample
from cryptonian.causality import find_lookahead
from cryptonian.indicators import atr
from cryptonian.regime import classify, latest
from cryptonian.rehearsal import made_up_prices
from cryptonian.strategies import GRIDS, Breakout, Pullback, Squeeze, Trend, variants
from cryptonian.strategy import Context, Position
from cryptonian.validation import neighbour_share
from tests.sim import BTC, ETH, market

H4 = 4 * HOUR
T0 = 1_767_571_200


def candles(closes, wick=1.0, volumes=None, step=H4):
    out, last = [], closes[0]
    for i, c in enumerate(closes):
        out.append(Bar(T0 + i * step, last, max(last, c) + wick, min(last, c) - wick, c, volumes[i] if volumes else 10.0))
        last = c
    return out


def mirror(bars, about=1_000.0):
    """The same market upside down."""
    return [Bar(b.start, 2 * about - b.open, 2 * about - b.low, 2 * about - b.high, 2 * about - b.close, b.volume) for b in bars]


def ask(strategy, bars, position=None, now=None):
    now = now or bars[-1].start + strategy.timeframe
    return strategy.decide(Context("BTC", now, tuple(bars[-strategy.lookback:]), position, {}))


def held(direction, bars, ago, stop):
    return Position(direction, 1, bars[-ago].open, stop, None, bars[-ago].start)


def zigzag(n, price=1_000.0, size=2.0):
    return [price + (size if i % 2 else -size) for i in range(n)]


def climb(n, start=1_000.0, step=1.0):
    """Two steps up, one step down."""
    out, p = [], start
    for i in range(n):
        p += -step if i % 3 == 2 else step
        out.append(p)
    return out


# A. Trend ---------------------------------------------------------------------------------------
TREND = Trend(H4, slow=50, stop_atr=3.0)


def test_trend_buys_a_rising_market_with_a_volatility_stop():
    bars = candles(climb(260))
    d = ask(TREND, bars)
    assert d.action == "LONG"
    assert d.stop == pytest.approx(bars[-1].close - 3 * atr(bars[-21:]))
    assert d.reason and d.against


def test_trend_sells_a_falling_market():
    d = ask(TREND, mirror(candles(climb(260))))
    assert d.action == "SHORT" and d.stop > 740


def test_trend_ignores_a_market_that_goes_nowhere():
    assert ask(TREND, candles(zigzag(260))).action == "STAND_ASIDE"


def test_trend_needs_the_trending_regime():
    # The averages say up, but the last 30 candles have only gone back and forth.
    bars = candles(climb(220) + [1_074 + (1 if i % 2 else -1) for i in range(31)] + [1_077])
    assert latest(bars) == "ranging"
    d = ask(TREND, bars)
    assert d.action == "STAND_ASIDE" and "ranging" in d.reason


def test_trend_leaves_when_the_close_crosses_the_slow_average():
    bars = candles(climb(260) + [1_050])
    assert ask(TREND, bars, held(1, bars, 30, stop=900)).action == "EXIT"


# Trailing stop, shared by A, B and F ------------------------------------------------------------
def test_the_stop_follows_the_best_close_since_entry():
    bars = candles(climb(260))
    d = ask(TREND, bars, held(1, bars, 10, stop=900))
    assert d.action == "HOLD"
    assert d.stop == pytest.approx(max(b.close for b in bars[-10:]) - 3 * atr(bars[-21:]))


def test_the_best_close_before_entry_does_not_count():
    bars = candles(climb(250) + [1_110] + [1_084, 1_085, 1_086])
    d = ask(TREND, bars, held(1, bars, 3, stop=900))
    assert d.stop < 1_086


def test_a_close_beyond_the_trailing_stop_exits_instead_of_leaving_a_stop_on_the_wrong_side():
    bars = candles(climb(250) + [1_110, 1_150, 1_100])
    d = ask(Trend(H4, slow=50, stop_atr=2.0), bars, held(1, bars, 8, stop=900))
    assert d.action == "EXIT" and "trailing" in d.reason


def test_a_short_trails_downwards():
    bars = mirror(candles(climb(260)))
    d = ask(TREND, bars, held(-1, bars, 10, stop=1_100))
    assert d.action == "HOLD" and bars[-1].close < d.stop < 1_100


# B. Breakout ------------------------------------------------------------------------------------
BREAK = Breakout(H4, channel=20, volume=1.5)


def breakout(volume, last=1_006.0):
    return candles(zigzag(259) + [last], volumes=[10.0] * 259 + [volume])


def test_breakout_needs_a_close_beyond_the_channel_and_heavy_volume():
    d = ask(BREAK, breakout(15.0))
    assert d.action == "LONG" and d.stop < 1_006 and "volume" in d.reason
    assert ask(BREAK, breakout(14.9)).action == "STAND_ASIDE"
    assert ask(BREAK, breakout(50.0, last=1_002.9)).action == "STAND_ASIDE"


def test_breakdown_is_sold():
    assert ask(BREAK, mirror(breakout(20.0))).action == "SHORT"


def test_volume_is_compared_with_the_same_time_of_day():
    # Every sixth candle is always busy, so 30 is normal for it and no confirmation at all.
    volumes = [30.0 if (259 - i) % 6 == 0 else 10.0 for i in range(260)]
    assert ask(BREAK, candles(zigzag(259) + [1_006.0], volumes=volumes)).action == "STAND_ASIDE"


def test_no_volume_at_all_is_not_a_confirmation():
    assert ask(BREAK, candles(zigzag(259) + [1_006.0], volumes=[0.0] * 260)).action == "STAND_ASIDE"


# C. Pullback ------------------------------------------------------------------------------------
PULL = Pullback(H4, trend=50, depth=1.5)


def pullback(drop, turn):
    top = climb(260)
    low = top[-1] - drop
    return candles(top + [top[-1] - drop / 2, low, low + turn])


def test_pullback_buys_the_turn_after_a_dip_in_an_uptrend():
    bars = pullback(8, 7)
    d = ask(PULL, bars)
    last, width = bars[-1].close, atr(bars[-21:])
    assert d.action == "LONG"
    assert d.stop == pytest.approx(last - 2 * width) and d.target == pytest.approx(last + 4 * width)


def test_pullback_waits_for_the_turn_and_for_enough_depth():
    assert ask(PULL, pullback(8, 1)).action == "STAND_ASIDE"
    assert ask(PULL, pullback(3, 2.9)).action == "STAND_ASIDE"


def test_pullback_does_not_buy_a_dip_against_the_trend():
    down = [2_000 - c for c in climb(260)]
    assert ask(PULL, candles(down + [down[-1] - 4, down[-1] - 8, down[-1] - 1])).action != "LONG"


def test_pullback_sells_a_failed_rally_in_a_downtrend():
    assert ask(PULL, mirror(pullback(8, 7))).action == "SHORT"


def test_pullback_leaves_when_the_trend_is_lost():
    bars = candles(climb(260) + [1_050])
    assert ask(PULL, bars, held(1, bars, 5, stop=900)).action == "EXIT"
    bars = candles(climb(260))
    assert ask(PULL, bars, held(1, bars, 5, stop=900)).action == "STAND_ASIDE"


# F. Squeeze -------------------------------------------------------------------------------------
SQUEEZE = Squeeze(H4, window=20, share=0.25)


def test_squeeze_trades_the_break_out_of_an_unusually_narrow_range():
    bars = candles(zigzag(220, size=8.0) + zigzag(39, size=2.0) + [1_007.0])
    d = ask(SQUEEZE, bars)
    assert d.action == "LONG" and "narrow" in d.reason
    assert ask(SQUEEZE, mirror(bars)).action == "SHORT"


def test_squeeze_ignores_a_break_out_of_an_ordinary_range():
    # The range has been widening, so it is not narrow by its own standards.
    bars = candles(zigzag(220, size=2.0) + zigzag(39, size=4.0) + [1_010.0])
    assert ask(SQUEEZE, bars).action == "STAND_ASIDE"


# Rules that hold for all of them ----------------------------------------------------------------
ALL = [v for name in sorted(GRIDS) for v in variants(name)]
SOME = [TREND, BREAK, PULL, SQUEEZE]


@pytest.mark.parametrize("s", SOME, ids=lambda s: s.name)
def test_no_signal_without_enough_history(s):
    assert ask(s, candles(climb(s.lookback - 1))).reason == "not enough history"


@pytest.mark.parametrize("s", SOME, ids=lambda s: s.name)
def test_prices_that_never_move_give_no_signal(s):
    assert ask(s, candles([1_000.0] * 260, wick=0.0)).action == "STAND_ASIDE"


def test_no_signal_in_a_stressed_market():
    bars = candles(zigzag(245) + [1_002 + 6 * i * (1 if i % 2 else -1) for i in range(14)] + [1_100], volumes=[10.0] * 259 + [90.0])
    assert latest(bars) == "stressed"
    d = ask(BREAK, bars)
    assert d.action == "STAND_ASIDE" and "stressed" in d.reason


def test_a_hole_in_the_history_means_no_signal_and_no_position():
    bars = candles(climb(260))
    holed = [b._replace(start=b.start - 30 * DAY) for b in bars[:200]] + bars[200:]
    assert "hole" in ask(TREND, holed).reason
    assert ask(TREND, holed, held(1, holed, 5, stop=900)).action == "EXIT"
    assert ask(TREND, bars, now=bars[-1].start + 4 * DAY).action == "STAND_ASIDE"


@lru_cache(maxsize=None)
def small_moves(timeframe):
    """Tiny moves around 1,000, so that turning the market upside down barely changes percentages."""
    big = made_up_prices(["BTC"], days=250 if timeframe == H4 else 1_200, seed=5)["BTC"]
    base = big[0].open
    return [Bar(b.start, *(1_000 + (p / base - 1) / 100 for p in b[1:5]), b.volume) for b in resample(big, timeframe, now=1 << 60)]


@pytest.mark.parametrize("s", ALL, ids=lambda s: "%s-%s" % (s.name, "-".join(map(str, s.params.values()))))
def test_longs_and_shorts_are_mirror_images_and_only_the_lookback_matters(s):
    small = small_moves(s.timeframe)
    flipped, actions = mirror(small), set()
    turned = {"LONG": "SHORT", "SHORT": "LONG"}
    for n in range(s.lookback, len(small)):
        d = ask(s, small[:n])
        actions.add(d.action)
        assert ask(s, flipped[:n]).action == turned.get(d.action, d.action)
        if d.action in turned:
            side = 1 if d.action == "LONG" else -1
            assert (small[n - 1].close - d.stop) * side > 0
    assert actions == {"LONG", "SHORT", "STAND_ASIDE"}


def test_the_quick_regime_label_equals_the_full_calculation():
    bars = made_up_prices(["BTC"], days=60, seed=3)["BTC"]
    full = classify(bars)
    for k in range(1, len(bars), 37):
        assert latest(bars[:k]) == full[k - 1]
        assert latest(bars[max(0, k - 195):k]) == full[k - 1] or k < 195


@pytest.mark.parametrize("name", sorted(GRIDS))
def test_future_prices_cannot_change_past_signals(name):
    strategy = next(variants(name))
    prices = made_up_prices(["BTC"], days=150, seed=9)["BTC"]
    go = lambda bars: run([(market(bars, BTC, closures=False), strategy)], 50_000)
    assert len(go(prices).signals) >= 5
    assert find_lookahead(go, prices, cuts=12) == []


@pytest.mark.parametrize("name", sorted(GRIDS))
def test_a_portfolio_run_reconciles_and_never_liquidates(name):
    strategy = next(variants(name))
    prices = made_up_prices(["BTC", "ETH"], days=300, seed=4)
    r = run([(market(prices["BTC"], BTC, closures=False), strategy), (market(prices["ETH"], ETH, closures=False), strategy)], 50_000)
    assert r.trades and r.liquidations == 0
    assert r.equity[-1][1] == pytest.approx(50_000 + sum(t.net for t in r.trades))
    assert r.blocks["INVALID_STOP"] == 0


# The frozen settings ----------------------------------------------------------------------------
def test_the_settings_are_frozen():
    """Changing anything here after a run on real prices means a fresh holdout. See the protocol."""
    import cryptonian.strategies as s
    assert GRIDS == {
        "A-trend": {"timeframe": (H4, DAY), "slow": (50, 100, 200), "stop_atr": (2.0, 3.0)},
        "B-breakout": {"timeframe": (H4, DAY), "channel": (20, 40, 80), "volume": (1.5, 2.0)},
        "C-pullback": {"timeframe": (H4, DAY), "trend": (50, 100, 200), "depth": (1.5, 2.5)},
        "F-squeeze": {"timeframe": (H4, DAY), "window": (10, 20, 40), "share": (0.1, 0.25)},
    }
    assert (s.ATR_WINDOW, s.FAST_SHARE, s.TRAIL_ATR, s.VOLUME_DAYS) == (20, 5, 3.0, 20)
    assert (s.SWING, s.SLOPE, s.PULLBACK_STOP, s.PULLBACK_TARGET, s.WIDTHS) == (20, 10, 2.0, 4.0, 120)


def test_there_are_twelve_settings_each_and_48_in_total():
    assert [len(list(variants(n))) for n in sorted(GRIDS)] == [12] * 4
    assert len({(s.name, tuple(s.params.items())) for s in ALL}) == 48


@pytest.mark.parametrize("name", sorted(GRIDS))
def test_every_setting_can_be_compared_with_its_neighbours(name):
    keys = [tuple(s.params.values()) for s in variants(name)]
    assert all(list(s.params) == list(GRIDS[name]) for s in variants(name))
    assert all(neighbour_share({k: 1.0 for k in keys}, GRIDS[name], k) == 1.0 for k in keys)
