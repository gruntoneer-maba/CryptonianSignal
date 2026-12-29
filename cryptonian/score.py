"""What became of each spike alert, and of each burst of trading: the result of a purchase two minutes later, sold after an hour or after a day, all costs paid.

This is a record, not a test. It changes no rule and proves nothing about future alerts. To leave the tests alone, whose last
checks use prices that nobody has looked at yet, it does not count
- alerts before 1 January 2027: the final check of the spike test, never opened because the test failed before it, ends there;
- coins that also have a future: their prices belong to the final check of the futures tests, until that has been opened.
"""
from __future__ import annotations

from statistics import median
from typing import Any, Callable, Dict, List, Optional

from . import spot
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError
from .contracts import CONTRACTS
from .desk import Desk
from .spikes import MINUTE, after_costs

FROM = 1_798_761_600           # 2027-01-01 00:00 UTC
FUTURES_COUNT = False          # may become True only after the futures' final check has been opened
REACT = 2 * MINUTE             # the time a person needs, as in the spike test
SPANS = {"hour": HOUR, "day": DAY}
LATEST = 5 * HOUR              # the newest trade before the sale may be this old, in one request
GIVE_UP = 3 * DAY
FEW = 30


def left_out(s: Dict[str, Any]) -> Optional[str]:
    return "BEFORE" if s["ts"] < FROM else "FUTURE" if s["coin"] in CONTRACTS and not FUTURES_COUNT else None


def bought_at(s: Dict[str, Any]) -> int:
    """The first whole minute that begins two minutes after the alert or later."""
    return -(-int(s["ts"] + REACT) // MINUTE) * MINUTE


def look_up(source: CoinbasePublic, coin: str, buy: int, spans: Dict[str, int], x: Dict[str, Any], now: int) -> None:
    """Writes the price at `buy` and those after each span into `x`, once they exist. None means that nobody traded."""
    if "buy" not in x and now >= buy + 10 * MINUTE:
        bars = source.minutes(coin + "-USD", buy, buy + 9 * MINUTE)
        x["buy"] = next((b.open for b in bars if b.start >= buy), None)
    for name, span in spans.items():
        if x.get("buy") and name not in x and now >= buy + span + 2 * MINUTE:
            end = buy + span
            bars = [b for b in source.minutes(coin + "-USD", max(buy, end - LATEST), end) if b.start + MINUTE <= end]
            x[name] = bars[-1].close if bars else None


def update(desk: Desk, source: CoinbasePublic, now: int, deadline: Callable[[], bool]) -> None:
    """Called after each round of recording. Each price is asked for once it exists, and then kept."""
    failures = 0
    for table, s in [(table, s) for table in ("spikes", "bursts") for s in desk.spikes(max(FROM, now - DAY - GIVE_UP - HOUR), 500, table)]:
        if left_out(s):
            continue
        x, before = dict(s.get("score") or {}), s.get("score")
        try:
            look_up(source, s["coin"], bought_at(s), SPANS, x, now)
        except DataError as e:
            failures += 1
            desk.log(now, s["coin"], "SPIKE_NOT_SCORED", str(e))
        if x != (before or {}):
            desk.score_spike(s["id"], x, table)
        if failures >= 3 or deadline():
            break


def results(desk: Desk, s: Dict[str, Any], fee: float) -> Dict[str, Optional[float]]:
    x = s.get("score") or {}
    book = s["cost"] if s.get("cost") is not None else (desk.get("spot.costs", {}).get(s["coin"]) or {}).get("share")
    return {k: after_costs(x[k] / x["buy"] - 1, book, fee) if x.get("buy") and x.get(k) and book is not None else None for k in SPANS}


def view(desk: Desk, now: int, table: str = "spikes") -> Dict[str, Any]:
    """For bursts of trading, those with a rising and with a falling price are also added up apart: they are different news."""
    fee, rows = spot.fee(desk), []
    for s in desk.spikes(now - 400 * DAY, 20_000, table):
        why, r, x = left_out(s), results(desk, s, fee["share"]), s.get("score") or {}
        lost = why is None and ("buy" in x and not x["buy"] or any(k in x and r[k] is None for k in SPANS) or not all(k in x for k in SPANS) and now > bought_at(s) + DAY + GIVE_UP)
        rows.append({"id": s["id"], "coin": s["coin"], "ts": s["ts"], "rise": s["rise"] if table == "spikes" else s["change"], "times": s["times"], "why": why or ("NO_PRICE" if lost else None if all(r[k] is not None for k in SPANS) else "WAITS"), **r})

    def total(k: str, which: Callable[[Dict[str, Any]], bool] = lambda r: True) -> Dict[str, Any]:
        all_: List[float] = [r[k] for r in rows if r[k] is not None and which(r)]
        return {"n": len(all_), "mean": sum(all_) / len(all_) if all_ else None, "middle": median(all_) if all_ else None, "gained": sum(v > 0 for v in all_), "worst": min(all_, default=None)}

    return {"rows": rows[:100], "hour": total("hour"), "day": total("day"), "no_price": sum(r["why"] == "NO_PRICE" for r in rows), "before": sum(r["why"] == "BEFORE" for r in rows),
            "futures": sum(r["why"] == "FUTURE" for r in rows), "from": FROM, "few": FEW, "fee": fee, "react": REACT, "now": now,
            "rising": {k: total(k, lambda r: r["rise"] >= 0) for k in SPANS}, "falling": {k: total(k, lambda r: r["rise"] < 0) for k in SPANS}}
