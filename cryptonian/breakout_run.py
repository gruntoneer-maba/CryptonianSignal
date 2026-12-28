"""Runs the breakout test of docs/BREAKOUT_PROTOCOL.md on Coinbase's past prices, in steps that can be stopped and repeated.

find: every signal since 2021. count: how many there are, before any profit is looked at. follow: what each purchase would have
brought. report: pass or fail on every line.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import breakout_test as bt
from .bars import HOUR
from .spike_history import Archive, History, coins
from .spike_run import Say, Store, _each
from .spike_test import FEE, STEPS, _net, mean

START, END = STEPS[0].learn[0], STEPS[-1].test[1]            # the final check starts at END and stays closed
LAST = END - bt.TAIL
IDEA = "HOME"                                                # its chart gave the idea, so it can't be evidence
RANDOM_SEED = 28_12_2026
Random = Callable[[Sequence[Tuple[bt.Result, float]]], List[Optional[float]]]


def names(archive: Archive) -> List[str]:
    return [c for c in coins(archive) if c != IDEA]


def find(archive: Archive, store: Store, threads: int = 8, say: Say = print) -> List[str]:
    left = [c for c in names(archive) if store.read("signals", c) is None]
    return _each(left, lambda c: bt.find(History(archive, c, END), START, LAST), lambda c, found: store.write("signals", c, found), threads, say)


def signals_of(archive: Archive, store: Store) -> Dict[str, List[bt.Signal]]:
    out = {}
    for c in names(archive):
        rows = store.read("signals", c)
        if rows is None:
            raise SystemExit("The signals of %s are not known yet. Run the step 'find' first." % c)
        out[c] = [bt.Signal(*x) for x in rows]
    return out


def count(archive: Archive, store: Store) -> Tuple[str, bool]:
    """The table of counts, and whether any setting can reach the number of trades that line 1 asks for."""
    found = bt.counts([s for v in signals_of(archive, store).values() for s in v])
    text = ["Daytime signals (%s), without any look at profit" % ", ".join(s.name for s in STEPS)]
    text += ["+%2.0f%%, %s coins: %s, together %d" % (100 * b, g, ", ".join(map(str, n)), sum(n)) for (b, g), n in found.items()]
    return "\n".join(text), max(sum(n) for n in found.values()) >= bt.LEAST_TRADES


def follow(archive: Archive, store: Store, threads: int = 8, say: Say = print) -> List[str]:
    signals = signals_of(archive, store)
    if not count(archive, store)[1]:
        raise SystemExit("Too few signals. The rules say: stop here and ask the owner.")

    def work(coin: str) -> List[Any]:
        h, rows, done = History(archive, coin, END), [], {}  # type: History, List[Any], Dict[Any, Any]
        for s in signals[coin]:
            for stop in bt.STOPS:
                for delay in (bt.DELAY, bt.LATE):
                    key = (s.t, stop, delay)                 # the same hour can be a signal of both sizes
                    if key not in done:
                        done[key] = bt.follow(h, s.t, stop, delay, s.price * (1 + bt.CHASE))
                        rows.append([s.t, stop, delay, done[key]])
        return rows
    left = [c for c in signals if signals[c] and store.read("results", c) is None]
    return _each(left, work, lambda c, rows: store.write("results", c, rows), threads, say)


def load(archive: Archive, store: Store) -> Tuple[List[bt.Signal], bt.Trades]:
    signals, results = [], {}                                # type: List[bt.Signal], bt.Trades
    for coin, found in signals_of(archive, store).items():
        signals += found
        if found:
            rows = store.read("results", coin)
            if rows is None:
                raise SystemExit("The trades of %s are not known yet. Run the step 'follow' first." % coin)
            for t, stop, delay, r in rows:
                results[(coin, t, stop, delay)] = None if r is None else bt.Result(*r)
    return signals, results


def bitcoin_buyer(archive: Archive) -> Random:
    """What Bitcoin did over the same hours, after the same fee."""
    h = History(archive, "BTC", END)

    def price(t: float) -> float:
        while True:
            b = h.bar(HOUR, int(t))
            if b:
                return b.close
            t -= HOUR
    return lambda pairs: [_net(price(r.bought), price(min(r.sold, END - HOUR)), FEE) for r, _ in pairs]


def random_buyer(archive: Archive, threads: int = 24) -> Random:
    def one(pair: Tuple[bt.Result, float]) -> List[float]:
        h = History(archive, pair[0].coin, END)
        got = [bt.follow(h, m, pair[1]) for m in bt.random_moments(pair[0].coin, pair[0].t, RANDOM_SEED)]
        return [r.net for r in got if r is not None]

    def all_(pairs: Sequence[Tuple[bt.Result, float]]) -> List[Optional[float]]:
        with ThreadPoolExecutor(threads) as pool:
            return [x for got in pool.map(one, pairs) for x in got]
    return all_


def evaluate(signals: Sequence[bt.Signal], results: bt.Trades, bitcoin: Random, at_random: Random) -> Dict[str, Any]:
    """`bitcoin` and `at_random` give the profits of the two comparisons for the same trades."""
    nets = lambda rows: [r.net for r in rows]
    learned, chosen, tested, late = {}, {}, {}, []           # type: Dict[str, Any], Dict[str, Optional[bt.Setting]], Dict[str, List[bt.Result]], List[bt.Result]
    for step in STEPS:
        scores = {}
        for s in bt.SETTINGS:
            rows = bt.play(signals, results, s, bt.learn(step.learn))
            scores[s] = (len(rows), mean(nets(rows)))
        learned[step.name], pick = scores, bt.choose(scores)
        chosen[step.name] = pick
        tested[step.name] = bt.play(signals, results, pick, step.test) if pick else []
        late += bt.play(signals, results, pick, step.test, delay=bt.LATE) if pick else []
    whole = {s: [r for step in STEPS for r in bt.play(signals, results, s, step.test)] for s in bt.SETTINGS}
    around = {n: mean(nets(whole[n])) for n in {n for c in chosen.values() if c for n in bt.near(c)}}
    pairs = [(r, chosen[name][1]) for name in tested for r in tested[name]]
    compared = [[x for x in f(pairs) if x is not None] if pairs else [] for f in (bitcoin, at_random)]
    lines = bt.lines(tested, chosen, late, around, mean(compared[0]), mean(compared[1]))
    return {"learned": learned, "chosen": chosen, "tested": tested, "whole": whole, "lines": lines, "passed": all(x.passed for x in lines)}


# The report --------------------------------------------------------------------------------------------
HEAD = "Trades | Winners | Average | Middle | Won / lost |"


def _row(rows: Sequence[bt.Result]) -> str:
    nets = [r.net for r in rows]
    if not nets:
        return "0 | | | | |"
    won, lost = sum(x for x in nets if x > 0), -sum(x for x in nets if x < 0)
    return "%d | %.0f%% | %+.2f%% | %+.2f%% | %s |" % (len(nets), 100 * sum(x > 0 for x in nets) / len(nets), 100 * mean(nets), 100 * sorted(nets)[len(nets) // 2],
                                                     "%.2f" % (won / lost) if lost else "")


def name_of(s: Optional[bt.Setting]) -> str:
    return "none" if s is None else "+%.0f%%, stop %.0f%%, %s coins" % (100 * s[0], 100 * s[1], s[2])


def render(out: Dict[str, Any], signals: Sequence[bt.Signal], results: bt.Trades) -> str:
    """Everything that was tried, in one page. Profits are shares of the amount bought, after fees."""
    text = ["# BACKTEST: buying breakouts on Coinbase spot and holding for days", "",
            "Past prices, not paper trades and not real trades. **%s**" % ("PASSED lines 1 to 13" if out["passed"] else "FAILED"), "",
            "| # | Line | Found | Needed | Passed |", "|---|---|---|---|---|"]
    text += ["| %d | %s | %s | %s | %s |" % (x.number, x.name, x.found, x.needed, "yes" if x.passed else "**no**") for x in out["lines"]]
    text += ["", "## What was chosen, and how it did next", "", "| Period | Chosen before it | " + HEAD, "|" + "---|" * 7]
    text += ["| %s | %s | %s" % (s.name, name_of(out["chosen"][s.name]), _row(out["tested"][s.name])) for s in STEPS]
    text += ["", "## Every setting, in the years used for choosing", "", "| Years before | Setting | Trades | Average |", "|" + "---|" * 4]
    for step in STEPS:
        text += ["| %s | %s | %d | %s |" % (step.name, name_of(s), n, bt._pct(m)) for s, (n, m) in out["learned"][step.name].items()]
    text += ["", "## Every setting, in each test period", "", "| Setting | Period | " + HEAD, "|" + "---|" * 7]
    for s in bt.SETTINGS:
        text += ["| %s | %s | %s" % (name_of(s), step.name, _row(bt.play(signals, results, s, step.test))) for step in STEPS]
        text.append("| %s | together | %s" % (name_of(s), _row(out["whole"][s])))
    period = (STEPS[0].test[0], STEPS[-1].test[1])
    text += ["", "## Bought an hour later, and at night, in the test periods together", "", "| Setting | | " + HEAD, "|" + "---|" * 7]
    for s in bt.SETTINGS:
        text.append("| %s | an hour later | %s" % (name_of(s), _row(bt.play(signals, results, s, period, bt.LATE))))
        text.append("| %s | at night | %s" % (name_of(s), _row(bt.play(signals, results, s, period, day=False))))
    return "\n".join(text) + "\n"
