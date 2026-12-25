"""Data health. A blocking issue means no signal, never a guess."""
from __future__ import annotations

import math
from typing import Any, List, Mapping, NamedTuple, Optional, Sequence

from .bars import HOUR, Bar
from .contracts import ContractSpec
from .sessions import in_weekly_closure

MAX_HOURLY_JUMP = 0.30          # close to extreme, against the previous close
MAX_REFERENCE_DIFFERENCE = 0.03  # futures against spot at the same close
MAX_CLOCK_DRIFT = 5


class Issue(NamedTuple):
    code: str
    start: int
    end: int
    detail: str
    blocking: bool = True


def blocking(issues: Sequence[Issue]) -> List[Issue]:
    return [i for i in issues if i.blocking]


def check_series(bars: Sequence[Bar], step: int, closures: bool = True,
                 reference: Optional[Sequence[Bar]] = None) -> List[Issue]:
    """Check stored candles. Each issue depends only on that candle and earlier ones."""
    ref = {b.start: b.close for b in reference or ()}
    issues: List[Issue] = []
    prev: Optional[Bar] = None
    for b in bars:
        end = b.start + step

        def add(code: str, detail: str, block: bool = True) -> None:
            issues.append(Issue(code, b.start, end, detail, block))

        if prev is not None and b.start <= prev.start:
            add("DUPLICATE" if b.start == prev.start else "OUT_OF_ORDER", "after candle %d" % prev.start)
            continue
        if b.start % step:
            add("MISALIGNED", "start is not on a candle boundary")
        if prev is not None and b.start > prev.start + step:
            _gap(issues, prev.start + step, b.start, step, closures)
        if not _sane(b):
            add("BAD_CANDLE", "open %s high %s low %s close %s volume %s" % b[1:])
            continue
        if prev is not None and max(b.high / prev.close, prev.close / b.low) > 1 + MAX_HOURLY_JUMP * step / HOUR:
            add("BAD_TICK", "moved more than the plausible limit from %s" % prev.close)
        if b.start in ref and abs(b.close / ref[b.start] - 1) > MAX_REFERENCE_DIFFERENCE:
            add("REFERENCE_MISMATCH", "close %s, reference %s" % (b.close, ref[b.start]))
        if b.volume == 0:
            add("ZERO_VOLUME", "no trades", False)
        prev = b
    return issues


def _gap(issues: List[Issue], start: int, end: int, step: int, closures: bool) -> None:
    missing = range(start, end, step)
    if closures and all(in_weekly_closure(t) for t in missing):
        issues.append(Issue("SCHEDULED_CLOSURE", start, end, "weekly maintenance", False))
    else:
        issues.append(Issue("GAP", start, end, "%d candles missing" % len(missing)))


def _sane(b: Bar) -> bool:
    prices = b[1:5]
    return (all(math.isfinite(x) for x in b[1:]) and min(prices) > 0 and b.volume >= 0
            and b.high >= max(b.open, b.close, b.low) and b.low <= min(b.open, b.close))


def check_live(last_seen: int, now: int, max_age: int, server_time: Optional[int] = None) -> List[Issue]:
    issues = []
    if now - last_seen > max_age:
        issues.append(Issue("STALE", last_seen, now, "no data for %d seconds" % (now - last_seen)))
    if server_time is not None and abs(server_time - now) > MAX_CLOCK_DRIFT:
        issues.append(Issue("CLOCK_DRIFT", now, now, "exchange clock differs by %d seconds" % (server_time - now)))
    return issues


def check_contract(spec: ContractSpec, live: Mapping[str, Any]) -> List[Issue]:
    changed = ["%s %r became %r" % (k, getattr(spec, k), live[k])
               for k in ("product_id", "underlying", "size", "tick", "currency") if getattr(spec, k) != live[k]]
    if changed:
        return [Issue("CONTRACT_CHANGED", 0, 0, "; ".join(changed))]
    if not live["tradable"]:
        return [Issue("NOT_TRADABLE", 0, 0, "the exchange has disabled or restricted this contract")]
    return []
