"""The panic-selling test against small, hand-made histories with a known answer."""
import math
import random
from datetime import datetime

import pytest

from cryptonian import panic_test as pt
from cryptonian.bars import DAY, HOUR
from cryptonian.spike_history import Trade
from cryptonian.spike_test import FEE, IRELAND, utc

from .test_spike_test import Fake

T0 = utc(2024, 1, 16)                          # a Tuesday in winter: UTC is Irish time. The crash hour starts here
END = T0 + 40 * DAY


def pair(t, p, usd):
    """A buy and a sale, each of this many dollars."""
    return [Trade(float(t), p, usd / p, True), Trade(t + 1.0, p, usd / p, False)]


def busy(a=T0 - 35 * DAY, b=T0, price=100.0, day=6e6):
    return [x for t in range(a, b, HOUR) for x in pair(t + 60, price, day / 48)]


def hours(prices, a=T0, usd=2e6):
    """One hour for each price, with this many dollars in it, or a list of them."""
    usd = usd if isinstance(usd, list) else [usd] * len(prices)
    return [x for i, (p, u) in enumerate(zip(prices, usd)) for x in pair(a + i * HOUR + 1800, p, u / 2)]


CRASH = [80.0, 78.0]                           # $20 million an hour, the low is 78
CALM = [80.0] * 9


def panic(crash=CRASH, calm=CALM, loud=20e6, quiet=1e6, more=()):
    return busy() + hours(crash, usd=loud) + hours(list(calm), a=T0 + len(crash) * HOUR, usd=quiet) + list(more)


def coin(rows, name="AAA", end=END):
    return Fake(rows, name, end, listed=T0 - 60 * DAY)


def found(rows, start=T0 - DAY, end=T0 + 30 * DAY):
    return [(s.size, s.t) for s in pt.find(coin(rows), start, end)[0]]


DRY = T0 + 8 * HOUR                            # the low is in the second hour. The sixth hour after it closes here


def test_a_crash_gives_a_signal_once_the_selling_has_dried_up():
    signals, crashes = pt.find(coin(panic()), T0 - DAY, END)
    assert [(s.size, s.t) for s in signals] == [(0.15, DRY)]
    s = signals[0]
    assert (s.price, s.low, s.top) == (80.0, 78.0, 100.0) and s.day_usd == pytest.approx(6e6)
    assert [(c.size, c.t, c.price) for c in crashes] == [(0.15, T0 + HOUR, 80.0)]


def test_a_larger_crash_is_a_signal_of_both_sizes():
    assert found(panic([74.0, 70.0], [71.0] * 9)) == [(0.15, DRY), (0.25, DRY)]


def test_no_crash_without_a_fall_a_busy_coin_or_huge_volume():
    assert not found(panic([86.0], [86.0] * 9))                                       # 14% is too small
    assert not found(panic(loud=5e6, quiet=2e5))                                                 # $16 million in 24 hours, not 18
    thin = busy(day=4e6) + hours(CRASH, usd=20e6) + hours(CALM, a=T0 + 2 * HOUR, usd=1e6)
    assert not found(thin)                                                            # under $5 million a day


def test_the_selling_has_to_dry_up():
    assert found(panic([80.0, 78.0, 78.5, 77.0])) == [(0.15, T0 + 10 * HOUR)]         # a new low starts the six hours again
    assert not found(panic(calm=[80.0] * 60, quiet=6e6))                              # still more than a quarter of the busiest hour
    quiet = [6e6] * 10 + [1e6] * 30                                                   # after ten hours it calms down: (6+6+1)/3 is under 5
    assert found(panic(calm=[80.0] * 40, quiet=quiet)) == [(0.15, T0 + 13 * HOUR)]
    late = [6e6] * 49 + [1e6] * 20
    assert not found(panic(calm=[80.0] * 69, quiet=late))                             # more than 48 hours after the crash


def test_no_signal_once_half_of_the_fall_is_won_back():
    assert not found(panic(calm=[89.0] * 9))                                          # half way between 78 and 100 is 89
    assert found(panic(calm=[88.5] * 9)) == [(0.15, DRY)]


def test_a_halt_is_not_calm():
    rows = busy() + hours(CRASH, usd=20e6) + hours([80.0] * 8, a=T0 + 8 * HOUR, usd=1e6)
    assert found(rows) == [(0.15, T0 + 14 * HOUR)]


def test_the_low_counts_only_after_the_high():
    """A rise from 50 to 100 and a fall to 80 within a day: the low of the crash is 78, not 50."""
    rows = busy(price=50.0) + hours([50.0] * 2 + [100.0, 80.0, 78.0] + CALM, usd=[20e6] * 5 + [1e6] * 9)
    s = pt.find(coin(rows), T0 - DAY, END)[0][0]
    assert (s.top, s.low, s.t) == (100.0, 78.0, T0 + 11 * HOUR)


def test_minutes_decide_when_high_and_low_share_an_hour():
    first = pair(T0 + 60, 60.0, 5e6) + pair(T0 + 600, 110.0, 5e6) + pair(T0 + 1200, 85.0, 5e6)
    s = pt.find(coin(busy() + first + hours([90.0] * 9, a=T0 + HOUR, usd=1e6)), T0 - DAY, END)[0][0]
    assert (s.top, s.low) == (110.0, 85.0)


def test_five_days_between_signals_of_a_coin():
    again = lambda d: hours([80.0] * (24 * d - 11), a=T0 + 11 * HOUR, usd=1e6) + hours([64.0, 62.0] + [63.0] * 9, a=T0 + d * DAY, usd=[60e6] * 2 + [1e6] * 9)
    assert found(panic(more=again(3))) == [(0.15, DRY)]
    assert found(panic(more=again(7))) == [(0.15, DRY), (0.15, DRY + 7 * DAY)]


def test_later_prices_never_change_a_signal():
    rng = random.Random(4)
    rows = panic(more=hours([80 * math.exp(rng.gauss(0, 0.1)) for _ in range(400)], a=T0 + 11 * HOUR, usd=[1e8 if i % 50 == 0 else 5e5 for i in range(400)]))
    whole = pt.find(coin(rows), T0 - DAY, T0 + 30 * DAY)
    cut = pt.find(coin([x for x in rows if x.t < DRY]), T0 - DAY, T0 + 30 * DAY)
    assert len(whole[0]) > 1 and [s for s in whole[0] if s.t <= DRY] == cut[0] and [c for c in whole[1] if c.t <= DRY] == cut[1]


def test_daily_candles_never_hide_a_crash(monkeypatch):
    got = {}
    for look in (True, False):
        if not look:
            monkeypatch.setattr(pt, "_plausible", lambda h, day: True)
        for seed in range(12):
            rng, p, prices, usd = random.Random(seed), 100.0, [], []
            for _ in range(24 * 25):
                p *= math.exp(rng.gauss(0, 0.05 if rng.random() < 0.1 else 0.01))
                prices.append(p)
                usd.append(rng.choice((2e5, 5e5, 2e7)) if rng.random() < 0.2 else 2e5)
            got[look, seed] = pt.find(coin(busy() + hours(prices, usd=usd)), T0 - DAY, T0 + 25 * DAY)
    assert sum(len(got[True, s][0]) for s in range(12)) > 5
    assert all(got[True, s] == got[False, s] for s in range(12))


# Following ---------------------------------------------------------------------------------------------
SIGNAL = pt.Signal("AAA", 0.15, DRY, 80.0, 78.0, 100.0, 6e6)
STOP = 0.97 * 78.0


def run(prices, hold=DAY, delay=pt.DELAY, every=600, usd=5_000.0, more=()):
    later = [x for i, p in enumerate(prices) for x in pair(DRY + i * every, p, usd)]
    return pt.follow(coin(panic(calm=[80.0] * 6) + later + list(more)), SIGNAL, hold, delay)


def test_the_purchase_waits_and_the_sale_comes_after_the_holding_time():
    for hold in pt.HOLDS:
        r = run([79.0, 81.0] + [82.0] * 900, hold)
        assert r.entry == pytest.approx(82.0) and r.net_doubled < 2 * r.net and r.bought >= DRY + pt.DELAY
        assert r.reason == "TIME" and r.sold == pytest.approx(r.bought + hold, abs=700)
        assert r.net == pytest.approx((1 - FEE) / (1 + FEE) - 1)
        assert run([80.0] * 900, hold).net_doubled == pytest.approx((1 - 2 * FEE) / (1 + 2 * FEE) - 1)
        assert r.width == pytest.approx(1 - STOP / 82.0)


def test_it_never_pays_more_than_three_percent_above_the_signal():
    assert run([82.5] * 300) is None
    assert run([82.5] * 4 + [82.0] * 300).entry == pytest.approx(82.0)
    assert run([82.5] * 8 + [82.0] * 300) is None                                     # too late


def test_no_purchase_after_the_stop_price_was_touched():
    assert run([75.0, 80.0] + [80.0] * 300) is None                                   # before the ten minutes are over
    assert run([82.5, 82.5, 75.0] + [80.0] * 300) is None                             # while the order waits
    assert run([80.0] * 5 + [75.0] + [80.0] * 300, delay=pt.LATE) is None             # in the hour of waiting


def test_the_stop_never_moves():
    r = run([80.0] * 5 + [120.0] * 20 + [77.0] * 20 + [75.5, 75.0] + [75.0] * 300)
    assert (r.reason, r.exit) == ("STOP", pytest.approx(75.5))


def test_a_fall_through_the_limit_is_sold_at_the_next_check():
    r = run([80.0] * 5 + [50.0] * 300)
    clock = datetime.fromtimestamp(r.sold, IRELAND)
    assert r.reason == "FELL THROUGH" and r.exit == pytest.approx(50.0) and (clock.hour, clock.minute // 10) == (20, 1)


def test_a_coin_that_never_trades_again_loses_everything():
    r = run([80.0] * 5)
    assert (r.reason, r.net) == ("HALTED", -1.0)
    r = run([80.0] * 5, more=pair(DRY + 9 * DAY, 40.0, 5_000.0))
    assert r.exit == pytest.approx(40.0)


def test_a_random_purchase_has_no_stop_and_the_same_length():
    h = coin(busy() + [x for i in range(600) for x in pair(T0 + i * 600, 100.0 if i < 100 else 60.0, 5_000.0)])
    assert pt.hold(h, T0 + HOUR, 10 * HOUR) == pytest.approx((1 - FEE) / (1 + FEE) - 1)
    assert pt.hold(h, T0 + HOUR, 60 * HOUR) == pytest.approx(0.6 * (1 - FEE) / (1 + FEE) - 1)
    assert pt.hold(h, T0 - 60 * DAY, 10 * HOUR) is None                               # not traded yet


def test_random_prices_lose_the_costs_and_nothing_else():
    for hold in pt.HOLDS:
        out = []
        for seed in range(200):
            rng, p, prices = random.Random(seed), 80.0, []
            for _ in range(int(hold / 600) + 20):
                prices.append(p)
                p *= math.exp(rng.gauss(-0.5 * 0.003 ** 2, 0.003))
            r = run(prices, hold)
            if r:
                out.append((1 + r.net) * (1 + FEE) / (1 - FEE) - 1)
        spread = (sum(x * x for x in out) / len(out)) ** 0.5 / len(out) ** 0.5
        assert len(out) > 150 and abs(sum(out) / len(out)) < 3 * spread


# Judging -----------------------------------------------------------------------------------------------
def result(week, net, name="C1", hour=12):
    t = utc(2022, 1, 3) + week * 7 * DAY + hour * HOUR                                # a Monday
    return pt.Result(name, t, 1.0, t + 700.0, 1.0, "TIME", t + 1.0 * DAY, net, net - 0.012, 0.10)


def test_a_week_counts_once():
    rows = [result(0, 0.1, "C%d" % i) for i in range(9)] + [result(1, -0.1)]
    assert pt.average(rows) == pytest.approx(0) and len(pt.weeks(rows)) == 2
    sunday = pt.weeks([result(0, 0.1), result(0, 0.1, hour=7 * 24 - 1), result(0, 0.1, hour=7 * 24)])
    assert sorted(map(len, sunday.values())) == [1, 2]


def test_choosing_needs_fifteen_weeks_and_a_profit():
    a, b, c, d = pt.SETTINGS
    assert pt.choose({a: (14, 0.3), b: (15, 0.02), c: (40, 0.03), d: (40, None)}) == c
    assert pt.choose({a: (99, -0.01), b: (14, 0.3)}) is None


def test_the_neighbours_differ_in_one_thing():
    assert pt.near((0.15, DAY)) == [(0.25, DAY), (0.15, 5 * DAY)]


NAMES = [s.name for s in pt.STEPS]


def good():
    rng, s = random.Random(3), (0.15, DAY)
    rows = {n: [result(52 * k + 2 * i, 0.05 + rng.gauss(0, 0.06), "C%d" % (rng.randrange(60)), 12 + j) for i in range(18) for j in range(3)] for k, n in enumerate(NAMES)}
    return [rows, {n: s for n in rows}, [r for v in rows.values() for r in v], {n: 0.02 for n in pt.near(s)}, 0.01, 0.01]


def failed(args):
    return [x.number for x in pt.lines(*args) if not x.passed]


def test_a_clear_edge_passes_every_line_and_each_line_can_fail():
    assert failed(good()) == []
    a = good(); a[2] = [r._replace(net=-0.01) for r in a[2]]
    assert failed(a) == [7]
    a = good(); a[3] = {n: x for n, x in zip(a[3], (0.02, -0.01))}
    assert failed(a) == [11]
    a = good(); a[4] = 0.5
    assert failed(a) == [12]
    a = good(); a[5] = 0.5
    assert failed(a) == [13]
    a = good(); a[0] = {n: v[:30] for n, v in a[0].items()}
    assert 1 in failed(a)
    a = good(); a[0] = {n: [r._replace(net=-0.05, net_doubled=-0.06) for r in v] for n, v in a[0].items()}
    assert set(failed(a)) >= {2, 3, 4, 5, 6, 8, 9, 10, 12, 13, 14}
    a = good(); a[0] = {n: [r._replace(coin="HERO", net=r.net + 5) if r.coin == "C1" else r for r in v] for n, v in a[0].items()}
    assert 10 in failed(a)
    a = good(); a[0] = {n: [r._replace(net=r.net - 0.08 + (9 if r.t == v[0].t and n in NAMES[:3] else 0)) for r in v] for n, v in a[0].items()}
    assert 8 in failed(a)
    a = good(); a[0] = {n: v if n in NAMES[:3] else [r._replace(net=-0.01) for r in v] for n, v in a[0].items()}
    assert failed(a) == [9]


def test_no_trades_fail_every_line():
    empty = {n: [] for n in NAMES}
    assert len(failed([empty, {n: None for n in empty}, [], {}, None, None])) == 14


def test_the_luck_line_allows_for_every_setting_tried_on_spot():
    assert pt.TRIED == 24 and next(x for x in pt.lines(*good()) if x.number == 5).needed == "at most 0.208%"
