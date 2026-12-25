"""Checks that future data cannot change past signals."""
from __future__ import annotations

import random
from typing import Callable, List, Sequence

from .backtest import Result
from .bars import HOUR, Bar


def find_lookahead(runner: Callable[[Sequence[Bar]], Result], bars: Sequence[Bar], cuts: int = 50,
                   seed: int = 7) -> List[str]:
    """Rerun with the future removed, then with the future rewritten. Returns every difference.

    `runner` must build its strategy from the candles it is given. An empty list means that no
    signal, trade or account value before any cut depended on anything after it.
    """
    rnd = random.Random(seed)
    full = runner(bars)
    problems: List[str] = []
    for k in sorted(rnd.sample(range(len(bars) // 10, len(bars) - 1), cuts)):
        cut = bars[k - 1].start + HOUR
        scale = rnd.choice((0.5, 0.8, 1.25, 2.0))
        rewritten = [Bar(b.start, *(p * scale for p in b[1:5]), b.volume * 3) for b in bars[k:]]
        for name, other in (("removed", runner(bars[:k])), ("rewritten", runner(list(bars[:k]) + rewritten))):
            if _past(full, cut) != _past(other, cut):
                problems.append("results before %d changed when the future was %s" % (cut, name))
    return problems


def _past(r: Result, cut: int):
    # The last hour before the cut is left out: a run that ends there closes its positions early.
    return ([s for s in r.signals if s.time < cut],
            [t for t in r.trades if t.closed < cut],
            [e for e in r.equity if e[0] < cut])
