"""Defences against fooling ourselves: splits, a one-time holdout, and a count of every attempt."""
from __future__ import annotations

import json
import math
import sqlite3
import time
from pathlib import Path
from statistics import NormalDist
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple, Union

from .bars import Bar

EULER = 0.5772156649015329
Window = Tuple[int, int]


def split(bars: Sequence[Bar], shares: Sequence[float]) -> List[Sequence[Bar]]:
    if abs(sum(shares) - 1) > 1e-9:
        raise ValueError("shares must add up to 1")
    out, at, total = [], 0, 0.0
    for s in shares:
        total += s
        end = round(total * len(bars))
        out.append(bars[at:end])
        at = end
    return out


def walk_forward(start: int, end: int, train: int, test: int, embargo: int) -> List[Tuple[Window, Window]]:
    """Rolling (train, test) windows. The embargo keeps overlapping trades out of the test."""
    out, t = [], start
    while t + train + embargo + test <= end:
        a = t + train
        out.append(((t, a), (a + embargo, a + embargo + test)))
        t += test
    return out


class HoldoutUsed(Exception):
    """The final holdout has been spent. A second look would make it ordinary test data."""


class Holdout:
    def __init__(self, start: int, ledger: Union[str, Path]):
        self.start, self.ledger = start, Path(ledger)

    def research(self, bars: Sequence[Bar]) -> List[Bar]:
        return [b for b in bars if b.start < self.start]

    def open(self, bars: Sequence[Bar], strategy: str, now: Optional[int] = None) -> List[Bar]:
        """Spend the holdout on one frozen strategy. This is recorded before any data is returned."""
        if self.ledger.exists():
            raise HoldoutUsed("already used: " + self.ledger.read_text())
        self.ledger.parent.mkdir(parents=True, exist_ok=True)
        with open(self.ledger, "x") as f:
            json.dump({"holdout_start": self.start, "strategy": strategy, "opened": now or int(time.time())}, f)
        return list(bars)


class ExperimentLog:
    """Remembers every variant ever tried, because the best of many attempts looks good by luck."""

    def __init__(self, path: Union[str, Path]):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.execute("CREATE TABLE IF NOT EXISTS experiments(strategy TEXT, params TEXT, dataset TEXT, "
                        "daily_sharpe REAL, first_run INTEGER, PRIMARY KEY(strategy, params, dataset))")

    def record(self, strategy: str, params: Mapping[str, Any], dataset: str, daily_sharpe: Optional[float],
               now: Optional[int] = None) -> None:
        key = (strategy, json.dumps(params, sort_keys=True), dataset)
        with self.db:
            self.db.execute("INSERT INTO experiments VALUES(?,?,?,?,?) ON CONFLICT(strategy, params, dataset) DO UPDATE SET "
                            "daily_sharpe=excluded.daily_sharpe", key + (daily_sharpe, now or int(time.time())))

    def trials(self) -> int:
        return self.db.execute("SELECT count(*) FROM experiments").fetchone()[0]

    def sharpes(self) -> List[float]:
        return [r[0] for r in self.db.execute("SELECT daily_sharpe FROM experiments WHERE daily_sharpe IS NOT NULL")]


def deflated_sharpe(daily_sharpe: float, observations: int, skew: float, kurtosis: float, trials: int,
                    trial_variance: float) -> float:
    """Probability that the true Sharpe ratio is above zero, after `trials` attempts.

    Bailey and Lopez de Prado (2014). Sharpe ratios are per day, not annual. `kurtosis` is 3 for
    a normal distribution. `trial_variance` is the variance of the daily Sharpe across all trials.
    """
    z = NormalDist()
    luck = 0.0
    if trials > 1:
        luck = math.sqrt(trial_variance) * ((1 - EULER) * z.inv_cdf(1 - 1 / trials)
                                            + EULER * z.inv_cdf(1 - 1 / (trials * math.e)))
    spread = math.sqrt(1 - skew * daily_sharpe + (kurtosis - 1) / 4 * daily_sharpe ** 2)
    return z.cdf((daily_sharpe - luck) * math.sqrt(observations - 1) / spread)


def neighbours(grid: Mapping[str, Sequence[Any]], chosen: Tuple) -> List[Tuple]:
    """The settings one step away from `chosen` on a single axis."""
    near = []
    for i, axis in enumerate(grid.values()):
        at = list(axis).index(chosen[i])
        near += [chosen[:i] + (axis[j],) + chosen[i + 1:] for j in (at - 1, at + 1) if 0 <= j < len(axis)]
    return near


def neighbour_share(scores: Mapping[Tuple, float], grid: Mapping[str, Sequence[Any]], chosen: Tuple,
                    threshold: float = 0.0) -> float:
    """Share of the neighbours of `chosen` that also score above `threshold`."""
    near = [scores[k] for k in neighbours(grid, chosen)]
    return sum(s > threshold for s in near) / len(near) if near else 0.0
