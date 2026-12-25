"""Performance figures. Undefined figures are None, never zero and never infinity."""
from __future__ import annotations

import datetime as dt
import math
import random
import statistics
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from .backtest import Result, Trade
from .bars import DAY

YEAR_DAYS = 365  # these contracts trade every day


def drawdown(equity: Sequence[float]) -> float:
    peak, worst = -math.inf, 0.0
    for e in equity:
        peak = max(peak, e)
        worst = max(worst, 1 - e / peak)
    return worst


def daily_returns(start_equity: float, equity: Sequence[Tuple[int, float]]) -> List[float]:
    """An equity stamp marks the END of an hour, so midnight belongs to the day that just closed."""
    last: Dict[int, float] = {}
    for ts, e in equity:
        last[(ts - 1) // DAY] = e
    out, prev = [], start_equity
    for day in sorted(last):
        out.append(last[day] / prev - 1)
        prev = last[day]
    return out


def sharpe(returns: Sequence[float]) -> Optional[float]:
    """Annualised, against a zero cash rate."""
    if len(returns) < 2:
        return None
    sd = statistics.stdev(returns)
    return statistics.fmean(returns) / sd * math.sqrt(YEAR_DAYS) if sd > 0 else None


def sortino(returns: Sequence[float]) -> Optional[float]:
    if len(returns) < 2:
        return None
    down = math.sqrt(sum(min(0.0, r) ** 2 for r in returns) / len(returns))
    return statistics.fmean(returns) / down * math.sqrt(YEAR_DAYS) if down > 0 else None


def longest_losing_streak(nets: Sequence[float]) -> int:
    longest = current = 0
    for n in nets:
        current = current + 1 if n < 0 else 0
        longest = max(longest, current)
    return longest


def probability_of_ruin(trade_returns: Sequence[float], horizon: int, ruin: float = 0.10, runs: int = 2_000,
                        block: int = 5, seed: int = 11) -> Optional[float]:
    """Chance of falling `ruin` below the peak within `horizon` trades.

    Resamples the past trades in blocks, so losing streaks survive. It assumes that the future
    resembles the sample, which is the weakest assumption in the report.
    """
    n = len(trade_returns)
    if not n:
        return None
    rnd, hits = random.Random(seed), 0
    for _ in range(runs):
        e = peak = 1.0
        done = 0
        while done < horizon:
            at = rnd.randrange(n)
            for j in range(min(block, horizon - done)):
                e *= 1 + trade_returns[(at + j) % n]
                peak = max(peak, e)
                if e <= peak * (1 - ruin) + 1e-12:
                    done = horizon + 1
                    break
            else:
                done += block
        hits += done == horizon + 1
    return hits / runs


def trade_returns(result: Result) -> List[float]:
    out, e = [], result.start_equity
    for t in result.trades:
        out.append(t.net / e)
        e += t.net
    return out


def _group(trades: Sequence[Trade]) -> Dict[str, Any]:
    nets = [t.net for t in trades]
    gains, losses = sum(n for n in nets if n > 0), -sum(n for n in nets if n < 0)
    return {
        "trades": len(trades), "net": sum(nets), "gross": sum(t.gross for t in trades),
        "fees": sum(t.fees for t in trades), "funding": sum(t.funding for t in trades),
        "win_rate": sum(n > 0 for n in nets) / len(nets) if nets else None,
        "profit_factor": gains / losses if losses > 0 else None,
        "expectancy": statistics.fmean(nets) if nets else None,
        "expectancy_r": statistics.fmean(t.r_multiple for t in trades) if trades else None,
    }


def _by(trades: Sequence[Trade], key: Callable[[Trade], str]) -> Dict[str, Dict[str, Any]]:
    groups: Dict[str, List[Trade]] = {}
    for t in trades:
        groups.setdefault(key(t), []).append(t)
    return {k: _group(v) for k, v in sorted(groups.items())}


def summarise(r: Result, kind: str = "BACKTEST", regime_at: Optional[Callable[[int], str]] = None) -> Dict[str, Any]:
    """`kind` is BACKTEST, PAPER or REAL. The three are never combined."""
    if kind not in ("BACKTEST", "PAPER", "REAL"):
        raise ValueError(kind)
    returns = daily_returns(r.start_equity, r.equity)
    end = r.equity[-1][1] if r.equity else r.start_equity
    years = len(returns) / YEAR_DAYS
    hours = sum(r.funding_hours.values())
    out: Dict[str, Any] = {
        "kind": kind, "data": list(r.labels), "days": len(returns),
        "net_return": end / r.start_equity - 1,
        "annual_return": (end / r.start_equity) ** (1 / years) - 1 if years >= 1 and end > 0 else None,
        "max_drawdown": drawdown([r.start_equity] + [e for _, e in r.equity]),
        "sharpe": sharpe(returns), "sortino": sortino(returns),
        "longest_losing_streak": longest_losing_streak([t.net for t in r.trades]),
        "liquidations": r.liquidations, "halted_at": r.halted,
        "probability_of_ruin": probability_of_ruin(trade_returns(r), horizon=max(100, len(r.trades))),
        "funding_source_share": {k: v / hours for k, v in r.funding_hours.items()} if hours else {},
        "blocked": dict(r.blocks),
        "by_direction": _by(r.trades, lambda t: "LONG" if t.direction > 0 else "SHORT"),
        "by_underlying": _by(r.trades, lambda t: t.underlying),
        "by_year": _by(r.trades, lambda t: str(dt.datetime.fromtimestamp(t.closed, dt.timezone.utc).year)),
        "by_exit": _by(r.trades, lambda t: t.exit_reason),
    }
    out.update(_group(r.trades))
    if regime_at:
        out["by_regime"] = _by(r.trades, lambda t: regime_at(t.opened))
    return out
