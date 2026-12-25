"""Measures how far a proxy price series differs from the real contract."""
from __future__ import annotations

import math
import statistics
from typing import Dict, Sequence

from .bars import Bar


def compare(native: Sequence[Bar], proxy: Sequence[Bar], step: int) -> Dict[str, float]:
    n, p = {b.start: b.close for b in native}, {b.start: b.close for b in proxy}
    common = sorted(n.keys() & p.keys())
    basis = sorted((n[t] / p[t] - 1) * 10_000 for t in common)
    pairs = [(math.log(n[t] / n[t - step]), math.log(p[t] / p[t - step]))
             for t in common if t - step in n and t - step in p]
    a, b = [x for x, _ in pairs], [y for _, y in pairs]
    varied = len(pairs) > 2 and len(set(a)) > 1 and len(set(b)) > 1
    return {
        "bars_compared": len(common), "returns_compared": len(pairs),
        "return_correlation": _correlation(a, b) if varied else float("nan"),
        "return_difference_bps_mean": statistics.fmean(abs(x - y) for x, y in pairs) * 10_000 if pairs else float("nan"),
        "basis_bps_median": statistics.median(basis),
        "basis_bps_p1": basis[len(basis) // 100], "basis_bps_p99": basis[-1 - len(basis) // 100],
        "basis_bps_min": basis[0], "basis_bps_max": basis[-1],
    }


def _correlation(a: Sequence[float], b: Sequence[float]) -> float:
    # statistics.correlation needs Python 3.10, and the recorder's machine runs 3.9
    ma, mb = statistics.fmean(a), statistics.fmean(b)
    top = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return top / math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
