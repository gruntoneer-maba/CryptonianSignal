"""The moments when the owner was tempted to buy a coin and logged that instead, and what the purchase would have brought.

One tap keeps the coin and the time. The prices are looked up later, so nothing has to load while the finger is on the button.
It measures the owner's impulses, not a strategy, and never turns into a signal. The same prices stay untouched as on the
scorecard: see score.left_out. An urge about a coin that also has a future is kept and gets its result once that is allowed.
"""
from __future__ import annotations

import json
import re
from statistics import median
from typing import Any, Callable, Dict, List, Optional

from . import score, spot
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError
from .desk import Desk, Refused
from .spikes import MINUTE, after_costs, book_cost

SPANS = {"hour": HOUR, "day": DAY, "week": 7 * DAY}
MOODS = ("calm", "fomo", "unsure", "revenge", "bored")
SAME = HOUR                    # tapping again within this time is the same urge
BOUGHT = DAY                   # a real purchase written down this soon means that the urge won
STAKE = 100.0                  # euros put into each one, to add them up


def bought_at(ts: float) -> int:
    """The first whole minute after the tap. Nobody waits when the coin is already on the screen."""
    return -(-int(ts) // MINUTE) * MINUTE


def _get(desk: Desk, id: Any) -> Dict[str, Any]:
    u = next((u for u in desk.urges() if u["id"] == id), None)
    if u is None:
        raise Refused("NO_SUCH_ENTRY")
    return u


def add(desk: Desk, coin: Any, now: int) -> Dict[str, Any]:
    if not isinstance(coin, str) or not re.fullmatch(r"[A-Z0-9]{1,20}", coin) or coin not in spot.every(desk):
        raise Refused("NO_SUCH_COIN")
    last = next((u for u in desk.urges() if u["coin"] == coin and abs(now - u["ts"]) < SAME), None)
    if last:
        return dict(last, again=True, why=score.left_out(last))
    share = (desk.get("spot.costs", {}).get(coin) or {}).get("share")
    u = _get(desk, desk.save_urge(None, coin, now, {"mood": None, "cost": share}))
    return dict(u, again=False, why=score.left_out(u))


def feel(desk: Desk, id: Any, mood: Any) -> Dict[str, Any]:
    if mood is not None and mood not in MOODS:
        raise Refused("BAD_ENTRY")
    u = _get(desk, id)
    desk.save_urge(u["id"], u["coin"], u["ts"], dict(_kept(u), mood=mood))
    return _get(desk, id)


def _kept(u: Dict[str, Any]) -> Dict[str, Any]:
    return {k: v for k, v in u.items() if k not in ("id", "coin", "ts")}


def update(desk: Desk, source: CoinbasePublic, now: int, deadline: Callable[[], bool]) -> None:
    """Called after each round of recording. Each price is asked for once it exists, and then kept. An old one can still be found."""
    failures = 0
    for u in desk.urges():
        if failures >= 3 or deadline():
            break
        if score.left_out(u):
            continue
        x = dict(u)
        try:
            if x["cost"] is None and "thin" not in x:
                bids, asks = source.book(u["coin"] + "-USD")
                x["cost"] = book_cost(bids, asks, spot.TRIAL_USD)
                x["thin"] = x["cost"] is None
            score.look_up(source, u["coin"], bought_at(u["ts"]), SPANS, x, now)
        except DataError as e:
            failures += 1
            desk.log(now, u["coin"], "URGE_NOT_SCORED", str(e))
        if x != u:
            desk.save_urge(u["id"], u["coin"], u["ts"], _kept(x))


def _state(u: Dict[str, Any], r: Dict[str, Optional[float]], bought: bool, now: int) -> Optional[str]:
    """Why a result is missing or does not count, or None."""
    if bought:
        return "BOUGHT"
    why = score.left_out(u)
    if why:
        return why
    if u.get("thin"):
        return "THIN"
    start = bought_at(u["ts"])
    if "buy" in u and not u["buy"] or any(k in u and r[k] is None for k in SPANS) or any(k not in u and now > start + span + score.GIVE_UP for k, span in SPANS.items()):
        return "NO_PRICE"
    return None if all(k in u for k in SPANS) else "WAITS"


def view(desk: Desk, now: int) -> Dict[str, Any]:
    fee, rows = spot.fee(desk), []
    purchases = [e for e in desk.entries() if e.get("market") == "spot" and e.get("money") == "real" and e.get("kind") == "taken"]
    for u in desk.urges():
        r = {k: after_costs(u[k] / u["buy"] - 1, u["cost"], fee["share"]) if u.get("buy") and u.get(k) and u["cost"] is not None else None for k in SPANS}
        if score.left_out(u):
            r = dict.fromkeys(SPANS)
        bought = any(e["coin"] == u["coin"] and -HOUR <= e["opened"] - u["ts"] <= BOUGHT for e in purchases)
        rows.append({"id": u["id"], "coin": u["coin"], "ts": u["ts"], "mood": u["mood"], "price": u.get("buy"), "why": _state(u, r, bought, now), "counts": not bought, **r})

    def total(k: str) -> Dict[str, Any]:
        all_: List[float] = [r[k] for r in rows if r["counts"] and r[k] is not None]
        return {"n": len(all_), "sum_eur": STAKE * sum(all_), "mean": sum(all_) / len(all_) if all_ else None, "middle": median(all_) if all_ else None,
                "gained": sum(v > 0 for v in all_), "best": max(all_, default=None), "worst": min(all_, default=None)}

    return {"rows": rows, "totals": {k: total(k) for k in SPANS}, "n": len(rows), "stake": STAKE, "few": score.FEW, "fee": fee, "now": now,
            "left": {k: sum(r["why"] == k for r in rows) for k in ("BOUGHT", "BEFORE", "FUTURE", "THIN", "NO_PRICE", "WAITS")}}


def check(u: Any) -> Dict[str, Any]:
    """One urge from a backup."""
    try:
        good = (isinstance(u["coin"], str) and re.fullmatch(r"[A-Z0-9]{1,20}", u["coin"]) and all(isinstance(u[k], (int, float)) and not isinstance(u[k], bool) for k in ("id", "ts"))
                and (u["mood"] is None or u["mood"] in MOODS) and all(u.get(k) is None or isinstance(u[k], (int, float)) and u[k] >= 0 for k in ("cost", "buy", *SPANS)))
    except (KeyError, TypeError):
        good = False
    if not good:
        raise Refused("NOT_A_BACKUP")
    return u
