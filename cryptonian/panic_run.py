"""Runs the panic-selling test of docs/PANIC_PROTOCOL.md on Coinbase's past prices, in steps that can be stopped and repeated.

find: every crash since February 2020. count: how many weeks have one, before any profit is looked at. follow: what each purchase
would have brought. report: pass or fail on every line.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import panic_test as pt
from .bars import DAY, HOUR
from .breakout_test import _price, random_moments
from .spike_history import Archive, History, coins
from .spike_run import Say, Store, _each
from .spike_test import FEE, _net, mean

START, END = pt.STEPS[0].learn[0], pt.STEPS[-1].test[1]      # the final check starts at END and stays closed
LAST = END - pt.TAIL
RANDOM_SEED = 29_12_2026
WIDE = 5                                                     # this many coins in one week make a market-wide crash, for information
Compare = Callable[[Sequence[pt.Result]], List[Optional[float]]]


def find(archive: Archive, store: Store, threads: int = 8, say: Say = print) -> List[str]:
    left = [c for c in coins(archive) if store.read("signals", c) is None]
    return _each(left, lambda c: pt.find(History(archive, c, END), START, LAST), lambda c, found: store.write("signals", c, found), threads, say)


def found_in(archive: Archive, store: Store) -> Tuple[Dict[str, List[pt.Signal]], List[pt.Crash]]:
    signals, crashes = {}, []                                # type: Dict[str, List[pt.Signal]], List[pt.Crash]
    for c in coins(archive):
        rows = store.read("signals", c)
        if rows is None:
            raise SystemExit("The crashes of %s are not known yet. Run the step 'find' first." % c)
        signals[c] = [pt.Signal(*x) for x in rows[0]]
        crashes += [pt.Crash(*x) for x in rows[1]]
    return signals, crashes


def count(archive: Archive, store: Store) -> Tuple[str, bool]:
    """The table of counts, and whether any setting can reach the number of crash weeks that line 1 asks for."""
    found = pt.counts([s for v in found_in(archive, store)[0].values() for s in v])
    text = ["Daytime signals, without any look at profit"]
    text += ["-%.0f%%, %s: %d crash weeks, %d signals, %d coins" % ((100 * size, name) + n) for size, table in found.items() for name, n in table.items()]
    return "\n".join(text), max(table["together"][0] for table in found.values()) >= pt.LEAST_WEEKS


def follow(archive: Archive, store: Store, threads: int = 8, say: Say = print) -> List[str]:
    signals = found_in(archive, store)[0]
    if not count(archive, store)[1]:
        raise SystemExit("Too few crash weeks. The rules say: stop here and ask the owner.")

    def work(coin: str) -> List[Any]:
        h = History(archive, coin, END)
        return [[s.size, s.t, hold, delay, pt.follow(h, s, hold, delay)] for s in signals[coin] for hold in pt.HOLDS for delay in (pt.DELAY, pt.LATE)]
    left = [c for c in signals if signals[c] and store.read("results", c) is None]
    return _each(left, work, lambda c, rows: store.write("results", c, rows), threads, say)


def load(archive: Archive, store: Store) -> Tuple[List[pt.Signal], pt.Trades, List[pt.Crash]]:
    signals, results = [], {}                                # type: List[pt.Signal], pt.Trades
    by_coin, crashes = found_in(archive, store)
    for coin, found in by_coin.items():
        signals += found
        if found:
            rows = store.read("results", coin)
            if rows is None:
                raise SystemExit("The trades of %s are not known yet. Run the step 'follow' first." % coin)
            for size, t, hold, delay, r in rows:
                results[(coin, size, t, hold, delay)] = None if r is None else pt.Result(*r)
    return signals, results, crashes


def bitcoin_buyer(archive: Archive) -> Compare:
    """What Bitcoin did over the same hours, after the same fee."""
    h = History(archive, "BTC", END)
    return lambda rows: [_net(_price(h, int(r.bought)), _price(h, int(min(r.sold, END))), FEE) for r in rows]


def random_buyer(archive: Archive, threads: int = 24) -> Compare:
    """The average of five purchases of the same coin at random moments before, held as long."""
    def one(r: pt.Result) -> Optional[float]:
        h = History(archive, r.coin, END)
        return mean([x for x in (pt.hold(h, m, r.sold - r.bought) for m in random_moments(r.coin, r.t, RANDOM_SEED)) if x is not None])

    def all_(rows: Sequence[pt.Result]) -> List[Optional[float]]:
        with ThreadPoolExecutor(threads) as pool:
            return list(pool.map(one, rows))
    return all_


def at_once(archive: Archive) -> Callable[[pt.Crash, int], float]:
    """Buying at the close of the crash hour, without waiting and without a stop, from hourly candles. For information only."""
    seen: Dict[str, History] = {}

    def one(c: pt.Crash, hold: int) -> float:
        h = seen.setdefault(c.coin, History(archive, c.coin, END))
        return _net(c.price, _price(h, min(c.t + hold, END)), FEE)
    return one


def evaluate(signals: Sequence[pt.Signal], results: pt.Trades, bitcoin: Compare, at_random: Compare) -> Dict[str, Any]:
    """`bitcoin` and `at_random` give the profits of the two comparisons for the same trades, in the same order."""
    learned, chosen, tested, late = {}, {}, {}, []           # type: Dict[str, Any], Dict[str, Optional[pt.Setting]], Dict[str, List[pt.Result]], List[pt.Result]
    for step in pt.STEPS:
        scores = {}
        for s in pt.SETTINGS:
            rows = pt.play(signals, results, s, pt.learn(step.learn))
            scores[s] = (len(pt.weeks(rows)), pt.average(rows))
        learned[step.name], pick = scores, pt.choose(scores)
        chosen[step.name] = pick
        tested[step.name] = pt.play(signals, results, pick, step.test) if pick else []
        late += pt.play(signals, results, pick, step.test, delay=pt.LATE) if pick else []
    whole = {s: [r for step in pt.STEPS for r in pt.play(signals, results, s, step.test)] for s in pt.SETTINGS}
    around = {n: pt.average(whole[n]) for n in {n for c in chosen.values() if c for n in pt.near(c)}}
    rows = [r for name in tested for r in tested[name]]
    compared = [mean(list(pt.by_week(zip([r.t for r in rows], f(rows))).values())) if rows else None for f in (bitcoin, at_random)]
    lines = pt.lines(tested, chosen, late, around, compared[0], compared[1])
    return {"learned": learned, "chosen": chosen, "tested": tested, "whole": whole, "lines": lines, "passed": all(x.passed for x in lines)}


# The report --------------------------------------------------------------------------------------------
HEAD = "Crash weeks | Trades | Winners | Average per week | Average per trade | Won / lost by weeks |"


def _row(rows: Sequence[pt.Result]) -> str:
    if not rows:
        return "0 | 0 | | | | |"
    week = list(pt.by_week((r.t, r.net) for r in rows).values())
    won, lost = sum(x for x in week if x > 0), -sum(x for x in week if x < 0)
    return "%d | %d | %.0f%% | %s | %s | %s |" % (len(week), len(rows), 100 * sum(r.net > 0 for r in rows) / len(rows), pt._pct(mean(week)),
                                                 pt._pct(mean([r.net for r in rows])), "%.2f" % (won / lost) if lost else "")


def name_of(s: Optional[pt.Setting]) -> str:
    return "none" if s is None else "-%.0f%%, held %d day%s" % (100 * s[0], s[1] // DAY, "" if s[1] == DAY else "s")


def render(out: Dict[str, Any], signals: Sequence[pt.Signal], results: pt.Trades, crashes: Sequence[pt.Crash], now: Callable[[pt.Crash, int], float]) -> str:
    """Everything that was tried, in one page. Profits are shares of the amount bought, after fees."""
    table = lambda first: ["", first + HEAD, "|" + "---|" * (first.count("|") + 5)]
    text = ["# BACKTEST: buying after panic selling on Coinbase spot", "",
            "Past prices, not paper trades and not real trades. **%s**" % ("PASSED lines 1 to 14" if out["passed"] else "FAILED"), "",
            "| # | Line | Found | Needed | Passed |", "|---|---|---|---|---|"]
    text += ["| %d | %s | %s | %s | %s |" % (x.number, x.name, x.found, x.needed, "yes" if x.passed else "**no**") for x in out["lines"]]
    text += ["", "## What was chosen, and how it did next"] + table("| Period | Chosen before it | ")
    text += ["| %s | %s | %s" % (s.name, name_of(out["chosen"][s.name]), _row(out["tested"][s.name])) for s in pt.STEPS]
    text += ["", "## Every setting, in the years used for choosing", "", "| Years before | Setting | Crash weeks | Average per week |", "|" + "---|" * 4]
    for step in pt.STEPS:
        text += ["| %s | %s | %d | %s |" % (step.name, name_of(s), n, pt._pct(m)) for s, (n, m) in out["learned"][step.name].items()]
    text += ["", "## Every setting, in each test period"] + table("| Setting | Period | ")
    for s in pt.SETTINGS:
        text += ["| %s | %s | %s" % (name_of(s), step.name, _row(pt.play(signals, results, s, step.test))) for step in pt.STEPS]
        text.append("| %s | together | %s" % (name_of(s), _row(out["whole"][s])))
    period = (pt.STEPS[0].test[0], pt.STEPS[-1].test[1])
    text += ["", "## For information, in the test periods together", "", "A market-wide week has signals in at least %d coins." % WIDE] + table("| Setting | | ")
    for s in pt.SETTINGS:
        rows = out["whole"][s]
        wide = {w for w, v in pt.weeks(rows).items() if len({r.coin for r in v}) >= WIDE}
        for name, some in (("market-wide weeks", [r for r in rows if pt.week_of(r.t) in wide]), ("other weeks", [r for r in rows if pt.week_of(r.t) not in wide]),
                           ("bought an hour later", pt.play(signals, results, s, period, pt.LATE)), ("at night", pt.play(signals, results, s, period, day=False))):
            text.append("| %s | %s | %s" % (name_of(s), name, _row(some)))
    text += ["", "Buying at the crash itself, without waiting and without a stop, from hourly candles:", "", "| Setting | Crash weeks | Crashes | Average per week |", "|" + "---|" * 4]
    for s in pt.SETTINGS:
        some = pt.in_period(crashes, s[0], period)
        week = pt.by_week((c.t, now(c, s[1])) for c in some)
        text.append("| %s | %d | %d | %s |" % (name_of(s), len(week), len(some), pt._pct(mean(list(week.values())))))
    return "\n".join(text) + "\n"
