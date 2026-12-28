"""The breakout test against small, hand-made histories with a known answer."""
import math
import random
from datetime import datetime

import pytest

from cryptonian import breakout_test as bt
from cryptonian.bars import DAY, HOUR
from cryptonian.spike_history import Trade
from cryptonian.spike_test import FEE, IRELAND, utc

from .test_spike_test import Fake

T0 = utc(2024, 1, 15) + 12 * HOUR              # a Monday in winter: UTC is Irish time. The signal hour starts here
END = T0 + 40 * DAY


def pair(t, p, usd, spread=0.0):
    """A buy and a sale, each of this many dollars."""
    return [Trade(float(t), p * (1 + spread), usd / p, True), Trade(t + 1.0, p * (1 - spread), usd / p, False)]


def quiet(a=T0 - 8 * DAY, b=T0, price=1.0, usd=500.0, every=HOUR):
    """$24,000 a day at $500 a trade: a thin coin."""
    return [x for t in range(a, b, every) for x in pair(t + 60, price, usd)]


def later(prices, a=T0 + HOUR, every=10 * 60, usd=5_000.0):
    return [x for i, p in enumerate(prices) for x in pair(a + i * every, p, usd)]


def jump(to=1.2, usd=60_000.0):
    return pair(T0 + 1800, to, usd / 2)


def coin(rows, name="AAA", end=END):
    return Fake(rows, name, end, listed=T0 - 60 * DAY)


def found(rows, **kw):
    return [(s.size, s.t) for s in bt.find(coin(rows), T0 - DAY, T0 + 30 * DAY, **kw)]


def test_a_jump_out_of_a_quiet_week_is_a_signal_when_the_hour_closes():
    assert found(quiet() + jump(1.2)) == [(0.10, T0 + HOUR)]
    assert found(quiet() + jump(1.3)) == [(0.10, T0 + HOUR), (0.25, T0 + HOUR)]
    s = bt.find(coin(quiet() + jump()), T0, END)[0]
    assert (s.price, s.group) == (1.2, "thin") and s.day_usd == pytest.approx(24_000, rel=0.05)


def test_no_signal_without_a_quiet_week_money_or_age():
    assert not found(quiet() + pair(T0 - 3 * DAY, 1.25, 500) + jump(1.5))                      # the week was not quiet
    assert not found(quiet() + jump(1.08))                                                     # too small
    assert not found(quiet() + jump(usd=40_000.0))                                             # too little money
    assert not found(quiet(usd=10_000.0) + jump(usd=60_000.0))                                 # not ten times the usual hour
    assert not found(quiet(usd=100.0) + jump())                                                # under $10,000 a day
    assert not found([x for x in quiet() if not T0 - 4 * DAY <= x.t < T0 - 3 * DAY] + jump())  # a day without trades
    assert not bt.find(Fake(quiet() + jump(), "AAA", END, listed=T0 - 20 * DAY), T0, END)      # a new coin


def test_busy_coins_are_a_group_of_their_own():
    s = bt.find(coin(quiet(usd=10_000.0) + jump(usd=300_000.0)), T0, END)[0]
    assert s.group == "busy"


def test_one_signal_in_fourteen_days_for_each_size():
    rows = quiet() + jump(1.12) + quiet(T0 + HOUR, T0 + 5 * HOUR, 1.12) + pair(T0 + 5 * HOUR + 60, 1.3, 40_000.0)
    assert [s[0] for s in found(rows)] == [0.10]                # a second jump of 10% follows at once and gives nothing new


def test_later_prices_never_change_a_signal():
    rng = random.Random(4)
    rows = quiet() + jump(1.3) + later([1.3 * math.exp(rng.gauss(0, 0.05)) for _ in range(300)])
    whole = bt.find(coin(rows), T0 - DAY, T0 + 30 * DAY)
    cut = bt.find(coin([x for x in rows if x.t < T0 + HOUR]), T0 - DAY, T0 + 30 * DAY)
    assert whole and [s for s in whole if s.t <= T0 + HOUR] == cut


# Following ---------------------------------------------------------------------------------------------
def run(prices, stop=0.15, delay=bt.DELAY, limit=1.26, every=10 * 60, usd=5_000.0, more=()):
    return bt.follow(coin(quiet() + jump() + later(prices, every=every, usd=usd) + list(more)), T0 + HOUR, stop, delay, limit)


def test_the_purchase_waits_ten_minutes_and_pays_what_others_pay():
    r = run([1.19, 1.21] + [1.22] * 2500)
    assert r.entry == pytest.approx(1.22) and r.bought >= T0 + HOUR + bt.DELAY


def test_it_never_chases():
    assert run([1.4] * 200) is None                             # above the limit for more than an hour
    r = run([1.4, 1.4, 1.4, 1.25] + [1.25] * 2500)              # it comes back in time
    assert r.entry == pytest.approx(1.25)
    assert run([1.4] * 8 + [1.25] * 2500) is None               # it comes back too late


def test_the_order_takes_at_most_a_quarter_of_each_trade():
    r = run([1.20, 1.20, 1.21, 1.22, 1.23, 1.24] + [1.24] * 2500, usd=100.0)      # $25 of each purchase
    assert r.entry == pytest.approx(100 / sum(25 / p for p in (1.21, 1.22, 1.23, 1.24)))
    assert run([1.2] * 2500, usd=20.0) is None                  # too thin to fill $100 in an hour


def test_after_fourteen_days_it_is_sold():
    r = run([1.2] * 2500)
    assert r.reason == "TIME" and r.sold == pytest.approx(r.bought + bt.LONGEST, abs=700)
    assert r.net == pytest.approx((1 - FEE) / (1 + FEE) - 1) and r.net_doubled == pytest.approx((1 - 2 * FEE) / (1 + 2 * FEE) - 1)


def test_the_stop_sells_at_the_trades_that_follow():
    r = run([1.2] * 10 + [1.01, 1.0, 0.98] + [0.98] * 2500)     # the stop is at 1.02, its limit at 0.969
    assert (r.reason, r.exit) == ("STOP", pytest.approx(1.01))


def test_a_fall_through_the_limit_is_sold_at_the_next_check():
    r = run([1.2] * 10 + [0.7] * 2500)
    assert r.reason == "FELL THROUGH" and r.exit == pytest.approx(0.7)
    clock = datetime.fromtimestamp(r.sold, IRELAND)
    assert (clock.hour, clock.minute // 10) == (20, 1)


def test_the_stop_is_raised_only_at_eight_in_the_morning_and_evening():
    """The price goes to 2.0 and falls back to 1.5, which is more than 15% below."""
    def at(hours):
        n = hours * 6
        return [1.2] * 6 + [2.0] * (n - 6) + [1.5] * 2500
    early = run(at(5))                                          # back at 1.5 by 18:00, before the stop is raised at 20:00
    assert early.reason == "STOP" and early.exit == pytest.approx(1.5)
    assert datetime.fromtimestamp(early.sold, IRELAND).hour == 20 and early.sold % HOUR >= bt.REACT
    late = run(at(12))                                          # the stop at 1.70 is there already. 1.5 is below its limit
    assert late.reason == "FELL THROUGH" and datetime.fromtimestamp(late.sold, IRELAND).hour == 8


def test_the_stop_never_goes_down_and_follows_the_highest_price():
    prices = [1.2 + 0.01 * i for i in range(200)]               # up to 3.19 in 33 hours
    r = run(prices + [3.19] * 80 + [3.19 - 0.01 * i for i in range(300)])
    assert r.reason == "STOP" and r.exit == pytest.approx(3.19 * 0.85, abs=0.02)


def test_a_coin_that_never_trades_again_loses_everything():
    r = run([1.2] * 10)
    assert (r.reason, r.net) == ("HALTED", -1.0)


def test_a_halt_sells_after_the_restart():
    r = run([1.2] * 10, more=later([0.5] * 100, a=T0 + 20 * DAY))
    assert r.exit == pytest.approx(0.5) and r.sold >= T0 + 20 * DAY


def test_summer_time():
    t = utc(2024, 7, 1) + 12 * HOUR
    assert [datetime.fromtimestamp(c, IRELAND).hour for c in bt.checks(t, t + 2 * DAY)] == [20, 8, 20, 8]
    assert bt.checks(t, t + DAY)[0] == utc(2024, 7, 1) + 19 * HOUR


def test_random_prices_lose_the_costs_and_nothing_else():
    """No edge: before fees the average must be near zero, whatever the stop."""
    for stop in bt.STOPS:
        out = []
        for seed in range(150):
            rng, p, prices = random.Random(seed), 1.2, []
            for _ in range(700):                                # half an hour a step, 14 days and more
                p *= math.exp(rng.gauss(-0.5 * 0.015 ** 2, 0.015))
                prices.append(p)
            r = run(prices, stop=stop, every=1800, limit=None)
            out.append((1 + r.net) * (1 + FEE) / (1 - FEE) - 1)
        spread = (sum(x * x for x in out) / len(out)) ** 0.5 / len(out) ** 0.5
        assert abs(sum(out) / len(out)) < 3 * spread


def slow_sale(rows, r, stop):
    """The moment of the sale, found trade by trade instead of with candles."""
    level, high, waiting = r.entry * (1 - stop), r.entry, []
    todo = bt.checks(r.bought, r.bought + bt.LONGEST)
    price = r.entry
    for x in rows:
        if x.t <= r.bought:
            continue
        while todo and x.t >= todo[0]:
            waiting.append((todo.pop(0) + bt.REACT, max(level, high * (1 - stop))))
        while waiting and x.t >= waiting[0][0]:
            moment, level = waiting.pop(0)
            if price <= level:
                return moment
        if x.t > r.bought + bt.LONGEST:
            return r.bought + bt.LONGEST
        price, high = x.price, max(high, x.price)
        if price <= level:
            return x.t


@pytest.mark.parametrize("stop", bt.STOPS)
def test_candles_find_the_same_moment_as_every_single_trade(stop):
    reasons = set()
    for seed in range(60):
        rng, p, prices = random.Random(seed), 1.2, []
        for _ in range(1100):
            p *= math.exp(rng.gauss(0, 0.02 if seed % 2 else 0.004))
            prices.append(p)
        rows = quiet() + jump() + later(prices, every=1234)
        r = bt.follow(coin(rows), T0 + HOUR, stop)
        reasons.add(r.reason)
        moment = slow_sale(sorted(rows), r, stop)
        assert moment <= r.sold <= moment + (13 * HOUR if r.reason == "FELL THROUGH" else 1300)
    assert {"STOP", "TIME"} <= reasons


# Judging -----------------------------------------------------------------------------------------------
def result(i, net, name=None, days=5.0):
    t = utc(2024) + i * DAY
    return bt.Result(name or "C%d" % (i % 60), t, 1.0, t + 700.0, 1.0, "TIME", t + days * DAY, net, net - 0.012)


def test_two_trades_at_once():
    rows = [result(i, 0.1) for i in range(10)]
    made, final, fall = bt.account(rows, [0.15] * 10)
    assert made == 4 and final > 1 and fall == 0                # days 0, 1, 5, 6
    assert bt.account(rows, [0.30] * 10)[1] < final             # a wider stop means a smaller purchase


def test_the_neighbours_differ_in_one_thing_and_stay_in_the_group():
    assert bt.near((0.10, 0.15, "thin")) == [(0.25, 0.15, "thin"), (0.10, 0.30, "thin")]


def good():
    rng = random.Random(3)
    s = (0.10, 0.15, "thin")
    rows = {name: [result(i + 365 * k, 0.06 + rng.gauss(0, 0.1)) for i in range(100)] for k, name in enumerate(("2024", "2025", "2026 first half"))}
    late = [r for v in rows.values() for r in v]
    return [rows, {n: s for n in rows}, late, {n: 0.02 for n in bt.near(s)}, 0.01, 0.01]


def failed(args):
    return [x.number for x in bt.lines(*args) if not x.passed]


def test_a_clear_edge_passes_every_line_and_each_line_can_fail():
    assert failed(good()) == []
    a = good(); a[2] = [r._replace(net=-0.01) for r in a[2]]
    assert failed(a) == [6]
    a = good(); a[3] = {n: x for n, x in zip(a[3], (0.02, -0.01))}
    assert failed(a) == [10]
    a = good(); a[4] = 0.5
    assert failed(a) == [11]
    a = good(); a[5] = 0.5
    assert failed(a) == [12]
    a = good(); a[0] = {n: v[:40] for n, v in a[0].items()}
    assert 1 in failed(a)
    a = good(); a[0] = {n: [r._replace(net=-0.05, net_doubled=-0.06) for r in v] for n, v in a[0].items()}
    assert set(failed(a)) >= {2, 3, 4, 5, 7, 8, 9, 11, 12, 13}
    a = good(); a[0] = {n: [r._replace(coin="HERO" if r.coin == "C1" else r.coin, net=r.net + (5 if r.coin == "C1" else 0)) for r in v] for n, v in a[0].items()}
    assert 9 in failed(a)


def test_no_trades_fail_every_line():
    empty = {n: [] for n in ("2024", "2025", "2026 first half")}
    assert len(failed([empty, {n: None for n in empty}, [], {}, None, None])) == 13


def test_random_moments_are_in_the_ninety_days_before_and_in_waking_hours():
    got = bt.random_moments("AAA", T0, 1)
    assert got == bt.random_moments("AAA", T0, 1) and len(set(got)) == 5
    assert all(T0 - 90 * DAY <= m < T0 and 7 <= datetime.fromtimestamp(m, IRELAND).hour < 23 for m in got)
