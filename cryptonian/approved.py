"""Which strategies the app may run on real prices. The list is EMPTY: none has passed the approved test.

A strategy belongs here only after it has passed all 16 lines of docs/PHASE2_PROTOCOL.md and the owner has said go.
Nothing in the app, no setting and no imported file, can add one. While the list is empty the app never
runs a strategy on a real price.
"""
from __future__ import annotations

from typing import Any, Dict, NamedTuple, Tuple


class Approved(NamedTuple):
    strategy: str
    params: Dict[str, Any]
    directions: Tuple[int, ...]
    coins: Tuple[str, ...]
    no_shorts: Tuple[str, ...]
    since: int                 # start of paper trading, UTC seconds


APPROVED: Tuple[Approved, ...] = ()
