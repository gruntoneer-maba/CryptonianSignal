"""What a strategy is. Backtest, paper and live engines all call the same `decide` method.

A strategy must be a pure function of its Context: no clock, no files, no memory between calls.
That is what makes a signal reproducible, and what lets causality.py prove it cannot see the future.
"""
from __future__ import annotations

from typing import Any, Dict, Mapping, NamedTuple, Optional, Protocol, Sequence, Tuple

from .bars import Bar

ACTIONS = ("LONG", "SHORT", "EXIT", "HOLD", "STAND_ASIDE")


class Position(NamedTuple):
    direction: int
    contracts: int
    entry: float
    stop: float
    target: Optional[float]
    opened: int


class Context(NamedTuple):
    underlying: str
    now: int                                    # decision time, UTC seconds
    bars: Tuple[Bar, ...]                       # the last `lookback` CLOSED candles
    position: Optional[Position]
    aux: Mapping[str, Tuple[Tuple[int, float], ...]]  # e.g. funding, open interest, up to `now`


class Decision(NamedTuple):
    action: str
    stop: Optional[float]     # required for LONG and SHORT; on HOLD it can only tighten the stop
    target: Optional[float]
    reason: str
    against: str              # the strongest argument against the trade


class Strategy(Protocol):
    name: str
    timeframe: int
    lookback: int
    params: Dict[str, Any]

    def decide(self, ctx: Context) -> Decision: ...


def stand_aside(reason: str) -> Decision:
    return Decision("STAND_ASIDE", None, None, reason, "")


def build_context(strategy: Strategy, underlying: str, candles: Sequence[Bar], count: int, now: int,
                  position: Optional[Position], aux: Mapping[str, Sequence[Tuple[int, float]]]) -> Context:
    """`candles` are in the strategy's timeframe and the first `count` of them have closed by `now`."""
    window = tuple(candles[max(0, count - strategy.lookback):count])
    seen = {k: tuple(p for p in v if p[0] <= now) for k, v in aux.items()}
    return Context(underlying, now, window, position, seen)
