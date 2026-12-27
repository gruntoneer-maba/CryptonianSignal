"""The spike test against small, hand-made histories and against made-up markets with a known answer."""
import math
import random

import pytest

from cryptonian import spike_test as st
from cryptonian.bars import DAY, HOUR, Bar
from cryptonian.spike_history import BASE, OTHER, History, Trade, when
from cryptonian.spikes import EXITS

T0 = st.utc(2024, 6, 3) + 12 * HOUR            # a Monday, 13:00 in Ireland


class Fake:
    """A history made from a list of trades. Its candles are built from the same trades."""

    def __init__(self, rows, coin="AAA", end=T0 + 30 * DAY, listed=T0 - 60 * DAY):
        self.rows, self.coin, self.end, self.made = sorted(rows), coin, end, {}
        for width in (60, 300, HOUR, DAY):
            bars = {}
            for x in self.rows:
                bars.setdefault(int(x.t // width * width), []).append(x)
            self.made[width] = {t: Bar(t, v[0].price, max(x.price for x in v), min(x.price for x in v), v[-1].price, sum(x.size for x in v)) for t, v in bars.items()}
        self.made[DAY].setdefault(listed, Bar(listed, 1, 1, 1, 1, 1))

    def days(self):
        return self.made[DAY]

    def bar(self, width, t):
        return self.made[width].get(int(t // width * width))

    def block(self, width, start):
        return {t: b for t, b in self.made[width].items() if start <= t < start + 300 * width}

    def trades(self, a, b):
        b = min(b, self.end)
        first = max(0, sum(x.t < a for x in self.rows) - 1)
        return [x for x in self.rows[first:] if x.t <= b]


def steady(price=100.0, a=T0 - 26 * HOUR, b=T0, every=30, usd=100.0, spread=0.0):
    """$288,000 a day at the start values, buys and sells in turn."""
    out = []
    for i, t in enumerate(range(int(a), int(b), every)):
        buy = i % 2 == 0
        p = price * (1 + (spread if buy else -spread))
        out.append(Trade(float(t), p, usd / p, buy))
    return out


def after(prices, start, every=2.0, usd=5000.0, spread=0.0):
    """A buy and a sale at each price."""
    out = []
    for i, p in enumerate(prices):
        out += [Trade(start + i * every, p * (1 + spread), usd / p, True), Trade(start + i * every + every / 2, p * (1 - spread), usd / p, False)]
    return out


def jump(to=110.0):
    return after([to] * 12, T0 + 1, every=4.0, usd=10_000.0)


def test_times_are_read_exactly():
    assert when("2024-06-03T12:00:00Z") == T0
    assert when("2024-06-03T12:00:01.25Z") == T0 + 1.25


# Finding -----------------------------------------------------------------------------------------------
def test_a_spike_is_found_once_for_each_size_it_reached():
    found = st.find(Fake(steady() + jump(110.0)), T0 - DAY, T0 + DAY)
    assert [(s.rise, T0 < s.t <= T0 + 60) for s in found] == [(0.05, True), (0.08, True)]


def test_the_app_looks_every_five_seconds_and_only_at_trades_already_made():
    s = st.find(Fake(steady() + jump()), T0 - DAY, T0 + DAY)[0]
    # $50,000 needs three pairs of trades at $10,000 each: the third purchase comes at T0 + 9
    assert s.t == T0 + 10
    assert s.day_usd == pytest.approx(288_000, rel=0.02)


def test_too_little_money_too_young_or_a_quiet_coin_is_no_spike():
    small = after([110.0] * 12, T0 + 1, every=4.0, usd=1_000.0)
    assert st.find(Fake(steady() + small), T0 - DAY, T0 + DAY) == []
    assert st.find(Fake(steady() + jump(), listed=T0 - 5 * DAY), T0 - DAY, T0 + DAY) == []
    assert st.find(Fake(steady(usd=50.0) + jump()), T0 - DAY, T0 + DAY) == []


def test_six_quiet_hours_for_each_coin():
    again = lambda h, p: [x._replace(t=x.t + h * HOUR) for x in after([p] * 12, T0 + 1, every=4.0, usd=60_000.0)]
    calm = steady(b=T0 + 10 * HOUR)
    assert len([s for s in st.find(Fake(calm + jump() + again(5, 110.0)), T0 - DAY, T0 + DAY) if s.rise == 0.05]) == 1
    assert len([s for s in st.find(Fake(calm + jump() + again(7, 110.0)), T0 - DAY, T0 + DAY) if s.rise == 0.05]) == 2


def test_the_fast_filters_never_hide_a_spike(monkeypatch):
    """The candles only rule hours and minutes out. Looking at every single one must find the same spikes."""
    rng = random.Random(5)
    for case in range(40):
        rows, price = steady(b=T0 - HOUR), 100.0
        for t in range(T0 - HOUR, T0 + 3 * HOUR, 20):
            price *= math.exp(rng.gauss(0, 0.012))
            rows.append(Trade(t + rng.random() * 19, price, rng.expovariate(1 / 3000.0) * (1 + 9 * (rng.random() < 0.2)) / price, rng.random() < 0.5))
        h = Fake(rows)
        quick = st.find(h, T0 - DAY, T0 + DAY)
        with monkeypatch.context() as m:
            m.setattr(st, "_busy_hours", lambda h, a, b: range(T0 - 2 * HOUR, T0 + 4 * HOUR, HOUR))
            m.setattr(st, "_busy_fives", lambda h, hours: ((t, [t]) for t in hours))
            m.setattr(st, "_busy_minutes", lambda h, hour, fives: list(range(hour, hour + HOUR, 60)))
            slow = st.find(h, T0 - DAY, T0 + DAY)
        assert quick == slow
        assert quick or case                    # at least the first case has spikes


def test_later_trades_never_change_an_earlier_spike():
    base = steady() + jump()
    seen = st.find(Fake(base), T0 - DAY, T0 + DAY)
    more = st.find(Fake(base + after([300.0, 20.0] * 50, T0 + 120)), T0 - DAY, T0 + DAY)
    assert [s for s in more if s.t <= T0 + 60] == seen


# Following ---------------------------------------------------------------------------------------------
def run(prices, rule, delay=120, spread=0.0, **kw):
    """`prices`: one a minute after the purchase becomes possible, each traded for the whole minute."""
    rows = steady() + after([110.0] * 60, T0 + 1, every=2.0, usd=500.0, spread=spread)
    for i, p in enumerate(prices):
        rows += after([p] * 30, T0 + delay + i * 60 + 0.5, every=2.0, usd=500.0, spread=spread)
    return st.follow(Fake(rows, **kw), T0, EXITS[rule], delay)


FEES = 0.995 / 1.005


def test_a_target_pays_the_target_price_less_two_fees():
    r = run([100.0, 104.0, 109.0], "target8")
    assert (r.reason, r.entry, r.exit) == ("TARGET", 100.0, pytest.approx(108.0))
    assert r.net == pytest.approx(1.08 * FEES - 1) and r.net_doubled == pytest.approx(1.08 * 0.99 / 1.01 - 1)


def test_a_stop_sells_at_the_trades_that_follow_not_at_the_stop():
    r = run([100.0, 101.0, 90.0, 120.0], "target8")
    assert (r.reason, r.exit) == ("STOP", pytest.approx(90.0)) and r.net == pytest.approx(0.9 * FEES - 1)


def test_a_trailing_exit_waits_for_the_person():
    r = run([100.0, 120.0, 114.0, 112.0, 111.0, 105.0, 105.0], "trail4")
    # seen in the third minute (114 is 5% below 120), sold two minutes later at what is paid then
    assert (r.reason, r.exit) == ("TRAIL", pytest.approx(111.0))


def test_after_an_hour_it_is_sold():
    r = run([100.0] * 60 + [103.0] * 5, "target8")
    assert (r.reason, r.exit) == ("TIME", pytest.approx(103.0)) and 3600 <= r.sold - T0 - 120 < 3605


def test_the_purchase_waits_for_the_delay_and_pays_what_others_pay():
    assert run([100.0, 109.0], "target8", spread=0.01).entry == pytest.approx(101.0)
    r = run([110.0] * 65, "target8", spread=0.01)
    assert (r.reason, r.exit) == ("TIME", pytest.approx(108.9)) and r.net == pytest.approx(0.99 / 1.01 * FEES - 1)
    assert r.net_doubled == pytest.approx(0.98 / 1.02 * 0.99 / 1.01 - 1, abs=0.0002)


def test_nobody_selling_to_you_means_no_purchase():
    rows = steady() + jump()
    assert st.follow(Fake(rows), T0, EXITS["target8"]) is None


def test_a_halt_sells_after_the_restart_and_a_lasting_one_loses_all():
    rows = steady() + after([100.0] * 60, T0 + 121)
    r = st.follow(Fake(rows + after([40.0] * 5, T0 + 3 * DAY)), T0, EXITS["target8"])
    assert r.exit == pytest.approx(40.0) and r.sold > T0 + 3 * DAY
    assert st.follow(Fake(rows), T0, EXITS["target8"]).net == -1.0


def test_a_thin_target_must_be_bought_before_it_counts():
    rows = steady() + after([100.0] * 30, T0 + 121) + [Trade(T0 + 300.0, 108.5, 0.1, True)] + after([95.5] * 2000, T0 + 301)
    assert st.follow(Fake(rows), T0, EXITS["target8"]).reason == "TIME"


def test_random_prices_lose_the_costs_and_nothing_else():
    """No edge goes in, so none may come out. The exits must not invent or hide a profit."""
    for drift, low, high in ((0.0, -0.006, 0.006), (0.03, 0.012, 0.035)):
        rng, before_fees = random.Random(11), []
        for case in range(250):
            rows, price = steady(b=T0 - 24 * HOUR), 100.0
            for i in range(1000):
                price *= math.exp(rng.gauss(drift / 720, 0.0025))
                rows.append(Trade(T0 + i * 5 + rng.random() * 4, price, 60 / price, rng.random() < 0.5))
            h = Fake(rows)
            before_fees += [(1 + st.follow(h, T0, rule).net) / FEES - 1 for rule in EXITS.values()]
        assert low < st.mean(before_fees) < high


# Playing and judging -----------------------------------------------------------------------------------
def result(coin, t, net):
    return st.Result(coin, t, 1.0, 1.0, "TIME", t + 3700.0, net, net - 0.01)


def test_one_trade_at_a_time_and_only_while_awake():
    s = [st.Spike("A", 0.05, T0, 1e6), st.Spike("B", 0.05, T0, 2e6), st.Spike("C", 0.05, T0 + 1800, 1e6), st.Spike("D", 0.05, T0 + 4000, 1e6),
         st.Spike("E", 0.05, T0 + 12 * HOUR, 1e6), st.Spike("F", 0.08, T0 + 5 * HOUR, 1e6)]
    results = {(x.coin, x.t, "trail4", 120): result(x.coin, x.t, 0.01) for x in s}
    period = (T0 - DAY, T0 + DAY)
    assert [r.coin for r in st.play(s, results, (0.05, "trail4"), period)] == ["B", "D"]
    assert [r.coin for r in st.play(s, results, (0.05, "trail4"), period, day=False)] == ["E"]
    results[("B", T0, "trail4", 120)] = None               # not bought, so the next one is free
    assert [r.coin for r in st.play(s, results, (0.05, "trail4"), period)] == ["A", "D"]


def test_choosing_needs_enough_trades_and_a_profit():
    assert st.choose({(0.05, "trail4"): (99, 0.9), (0.08, "trail4"): (100, 0.01), (0.12, "trail4"): (500, 0.02)}) == (0.12, "trail4")
    assert st.choose({(0.05, "trail4"): (500, -0.01), (0.08, "trail4"): (0, None)}) is None


def test_neighbours():
    assert st.near((0.05, "trail4")) == [(0.08, "trail4"), (0.05, "trail8")]
    assert len(st.near((0.08, "target8"))) == 3


def judged(net, spread=0.05, coins=60, trades=300, seed=3, late=0.01, around=0.01, at_random=0.0):
    rng, tested, start = random.Random(seed), {}, {s.name: s.test[0] for s in st.STEPS}
    for name in start:
        tested[name] = [result("C%d" % rng.randrange(coins), start[name] + i * 10 * HOUR, net + rng.gauss(0, spread)) for i in range(trades)]
    chosen = {name: (0.08, "target8") for name in tested}
    return {x.number: x for x in st.lines(tested, chosen, [result("A", T0, late)], {(0.05, "target8"): around}, at_random)}


def test_a_clear_edge_passes_every_line():
    assert all(x.passed for x in judged(0.02).values())


def test_each_line_can_fail():
    failed = lambda **kw: {n for n, x in judged(kw.pop("net", 0.02), **kw).items() if not x.passed}
    assert failed(trades=50) >= {1} and failed(coins=20) >= {1}
    assert failed(net=0.0045, spread=0.001) == {2, 5}
    assert failed(net=0.006, spread=0.15) >= {3, 4, 5, 7}
    assert failed(late=-0.01) == {6} and failed(around=-0.01) == {10} and failed(at_random=0.05) == {11}
    assert failed(net=-0.05) >= {2, 3, 4, 5, 7, 8, 9, 12}
    assert failed(coins=1) == {1, 9}


def test_no_trades_fail_every_line_that_counts_them():
    out = st.lines({"2024": [], "2025": [], "x": []}, {"2024": None, "2025": None, "x": None}, [], {}, None)
    assert not any(x.passed for x in out)


def test_luck_is_measured_by_whole_weeks():
    rng = random.Random(1)
    alone = [result("A", T0 + i * 7 * DAY, 0.01 + rng.gauss(0, 0.05)) for i in range(100)]
    together = [r._replace(t=T0 + i // 10 * 7 * DAY) for i, r in enumerate(sorted(alone, key=lambda r: r.net))]       # good weeks and bad weeks
    assert st.by_luck(together, 4000) > 2 * st.by_luck(alone, 4000)


def test_a_worthless_rule_rarely_beats_luck():
    rng, hits = random.Random(8), 0
    for _ in range(100):
        hits += st.by_luck([result("A", T0 + i * DAY, rng.gauss(0, 0.05)) for i in range(150)], 400) <= 0.05
    assert 0 <= hits <= 12


def test_the_random_moment_is_in_the_week_before_and_in_waking_hours():
    r = result("A", T0, 0.0)
    t = [st.random_moment(r, i) for i in range(200)]
    assert all(T0 - 7 * DAY < x <= T0 - HOUR and st.awake(x) for x in t) and len(set(t)) > 190
    assert st.random_moment(r, 1) == st.random_moment(r, 1)


class Two:
    """Both addresses over the same trades. `quicker` says which one has a free place next."""
    traded = frozenset(["X-USD"])

    def __init__(self, count, quicker):
        self.rows = [(i + 1, 1_700_000_000 + i // 3 * 2.1) for i in range(count)]       # three trades at each moment
        self.quicker, self.asked, self.kept = quicker, [], {}

    def has(self, path):
        return path in self.kept

    def free(self):
        return self.quicker()

    def get(self, path):
        import datetime
        import re
        if path not in self.kept:
            self.asked.append(path)
            stamp = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            if "candles" in path:
                width, a, b = (int(x) for x in re.search(r"granularity=(\d+)&start=(\d+)&end=(\d+)", path).groups())
                sums = {}
                for _, t in self.rows:
                    if a <= t < b + width:
                        sums[int(t) // width * width] = sums.get(int(t) // width * width, 0) + 2
                self.kept[path] = [[m, 5, 5, 5, 5, v] for m, v in sums.items()]
            elif "ticker" in path:
                limit, a, b = (int(x) for x in re.search(r"limit=(\d+)&start=(\d+)&end=(\d+)", path).groups())
                rows = sorted((r for r in self.rows if a <= r[1] <= b), key=lambda r: (r[1], -r[0]))[-limit:]      # at one moment, the lowest id counts as newest
                self.kept[path] = {"trades": [{"trade_id": str(i), "time": stamp(t), "price": "5", "size": "2", "side": "BUY" if i % 3 else "SELL"} for i, t in rows]}
            else:
                below = int(path.rsplit("=", 1)[1]) if "after" in path else 1 << 60
                rows = [r for r in self.rows if r[0] < below][-1000:]
                self.kept[path] = [{"trade_id": i, "time": stamp(t), "price": "5", "size": "2", "side": "buy" if i % 3 else "sell"} for i, t in rows]
        return self.kept[path]


def test_both_addresses_share_a_long_download_and_give_the_same_trades():
    a, b = 1_700_002_000, 1_700_008_000
    turns = [0]

    def alternate():
        turns[0] += 1
        return OTHER if turns[0] % 2 else BASE
    one, both = Two(20_000, lambda: OTHER), Two(20_000, alternate)
    want = History(one, "X", 1_800_000_000).trades(a, b)
    assert History(both, "X", 1_800_000_000).trades(a, b) == want and len(want) > 8000
    assert not any("/trades?" in p for p in one.asked)
    assert sum("/trades?" in p for p in both.asked) >= 3 and sum("/ticker?" in p for p in both.asked) >= 3
    before = len(both.asked)                                    # a second run asks nothing new, whichever address is free by then
    both.quicker = lambda: BASE
    assert History(both, "X", 1_800_000_000).trades(a, b) == want and len(both.asked) == before
