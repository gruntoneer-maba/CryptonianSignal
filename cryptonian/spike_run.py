"""Runs the spike test of docs/SPIKE_PROTOCOL.md on Coinbase's past prices, in three steps that can be stopped and repeated.

find: every spike since 2021. follow: what each purchase would have brought. report: pass or fail on every line.
"""
from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import spike_test as st
from .bars import HOUR
from .spike_history import Archive, History, coins
from .spikes import EXITS

START, END = st.STEPS[0].learn[0], st.STEPS[-1].test[1]      # the final check starts at END and stays closed
RANDOM_SEED = 27_12_2026
Say = Callable[[str], None]


def _each(names: Sequence[str], work: Callable[[str], Any], done: Callable[[str, Any], None], threads: int, say: Say) -> List[str]:
    failed = []
    with ThreadPoolExecutor(threads) as pool:
        jobs = {pool.submit(work, n): n for n in names}
        for i, job in enumerate(as_completed(jobs), 1):
            try:
                done(jobs[job], job.result())
            except Exception as e:                            # one coin must not stop the others, and is asked again next time
                failed.append(jobs[job])
                say("%s failed: %r" % (jobs[job], e))
            if i % 20 == 0:
                say("%d of %d coins" % (i, len(names)))
    return failed


class Store:
    """One small file for each coin and step, so that a stopped run goes on where it was."""

    def __init__(self, folder: Path):
        self.folder = folder
        folder.mkdir(parents=True, exist_ok=True)

    def path(self, step: str, coin: str) -> Path:
        return self.folder / ("%s-%s.json" % (step, coin))

    def read(self, step: str, coin: str) -> Any:
        p = self.path(step, coin)
        return json.loads(p.read_text()) if p.exists() else None

    def write(self, step: str, coin: str, what: Any) -> None:
        p = self.path(step, coin)
        p.with_suffix(".new").write_text(json.dumps(what))
        p.with_suffix(".new").replace(p)


def find(archive: Archive, store: Store, threads: int = 8, say: Say = print) -> List[str]:
    names = [c for c in coins(archive) if store.read("spikes", c) is None]
    return _each(names, lambda c: st.find(History(archive, c, END), START, END), lambda c, found: store.write("spikes", c, found), threads, say)


def spikes_of(archive: Archive, store: Store) -> Dict[str, List[st.Spike]]:
    out = {}
    for c in coins(archive):
        rows = store.read("spikes", c)
        if rows is None:
            raise SystemExit("The spikes of %s are not known yet. Run the step 'find' first." % c)
        out[c] = [st.Spike(*x) for x in rows if x[2] < END - 2 * HOUR]      # a later trade could need prices from the closed period
    return out


def follow(archive: Archive, store: Store, threads: int = 8, say: Say = print) -> List[str]:
    spikes = spikes_of(archive, store)

    def work(coin: str) -> List[Any]:
        h, rows = History(archive, coin, END), []
        for t in sorted({s.t for s in spikes[coin]}):
            path = st.Path(h, t - 600, t + max(st.DELAYS) + HOUR + 900)
            for name, rule in EXITS.items():
                for delay in st.DELAYS:
                    rows.append([t, name, delay, st.follow(h, t, rule, delay, path)])
        return rows
    names = [c for c in spikes if spikes[c] and store.read("results", c) is None]
    return _each(names, work, lambda c, rows: store.write("results", c, rows), threads, say)


def load(archive: Archive, store: Store) -> Tuple[List[st.Spike], st.Trades]:
    spikes, results = [], {}                                 # type: List[st.Spike], st.Trades
    for coin, found in spikes_of(archive, store).items():
        spikes += found
        if found:
            rows = store.read("results", coin)
            if rows is None:
                raise SystemExit("The trades of %s are not known yet. Run the step 'follow' first." % coin)
            for t, name, delay, r in rows:
                results[(coin, t, name, delay)] = None if r is None else st.Result(*r)
    return spikes, results


def evaluate(spikes: Sequence[st.Spike], results: st.Trades, at_random: Callable[[Sequence[Tuple[st.Result, str]]], List[Optional[float]]]) -> Dict[str, Any]:
    """`at_random` gives the profits of the same purchases made at a random moment of the week before."""
    nets = lambda rows: [r.net for r in rows]
    learned, chosen, tested, late = {}, {}, {}, []           # type: Dict[str, Any], Dict[str, Optional[st.Setting]], Dict[str, List[st.Result]], List[st.Result]
    for step in st.STEPS:
        scores = {}
        for s in st.SETTINGS:
            rows = st.play(spikes, results, s, step.learn)
            scores[s] = (len(rows), st.mean(nets(rows)))
        learned[step.name], pick = scores, st.choose(scores)
        chosen[step.name] = pick
        tested[step.name] = st.play(spikes, results, pick, step.test) if pick else []
        late += st.play(spikes, results, pick, step.test, delay=300) if pick else []
    whole = {s: [r for step in st.STEPS for r in st.play(spikes, results, s, step.test)] for s in st.SETTINGS}
    around = {n: st.mean(nets(whole[n])) for n in {n for c in chosen.values() if c for n in st.near(c)}}
    pairs = [(r, chosen[name][1]) for name in tested for r in tested[name]]
    random_nets = [x for x in at_random(pairs) if x is not None]
    lines = st.lines(tested, chosen, late, around, st.mean(random_nets))
    return {"learned": learned, "chosen": chosen, "tested": tested, "whole": whole, "random": random_nets, "lines": lines,
            "passed": all(x.passed for x in lines)}


def random_buyer(archive: Archive, threads: int = 8) -> Callable[[Sequence[Tuple[st.Result, str]]], List[Optional[float]]]:
    def one(pair: Tuple[st.Result, str]) -> Optional[float]:
        r, exit_name = pair
        got = st.follow(History(archive, r.coin, END), st.random_moment(r, RANDOM_SEED), EXITS[exit_name])
        return None if got is None else got.net

    def all_(pairs: Sequence[Tuple[st.Result, str]]) -> List[Optional[float]]:
        with ThreadPoolExecutor(threads) as pool:
            return list(pool.map(one, pairs))
    return all_
