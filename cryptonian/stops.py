"""Stop alerts for coins the owner already has at Coinbase.

The app can't sell and this is no stop order. It looks at the price after every round of recording, and live while the
spike alerts are on, and tells the owner once when the price has been at the stop or below it.

A stop may be raised at any time. Lowering it or switching it off takes a day, like every other limit, except in the first
minutes, when it may have been a typing error, and for a coin that has left the account.
"""
from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

from . import account, spot
from . import desk as d
from .bars import DAY
from .coinbase import CoinbasePublic, DataError
from .desk import Desk, Refused

SHARES = (0.05, 0.10, 0.20)
SMALL_EUR = 1.0                # crumbs need no alert
SECOND_THOUGHTS = 600
LOOK_BACK = 5 * 3600           # one request holds this many minutes


def known(desk: Desk, now: int) -> Dict[str, Dict[str, Any]]:
    """The stops in force. A lower one that has waited its day takes over here."""
    stops, changed = desk.get("stops", {}), False
    for coin, s in list(stops.items()):
        wait = s.get("wait")
        if wait and wait["at"] <= now:
            changed = True
            if wait["price"] is None:
                del stops[coin]
            else:
                stops[coin] = {"price": wait["price"], "set": wait["at"], "seen": wait["at"], "hit": None}
    if changed:
        desk.put("stops", stops)
    return stops


def owned(desk: Desk) -> Dict[str, Dict[str, Any]]:
    """Coins in the Coinbase account, by the last reading, that are worth an alert."""
    fx, held = desk.get("eurusd"), desk.get("account")
    s = account.spot_eur(held, fx["rate"] if fx else None) if held else None
    return {c["coin"]: c for c in (s or {"coins": []})["coins"] if (c["value"] or 0.0) >= SMALL_EUR}


def change(desk: Desk, coin: str, price: Optional[float], now: int) -> Dict[str, Any]:
    """Set, move or (None) switch off a stop. Returns {"waits_until": time} if that takes a day."""
    stops, market = known(desk, now), spot.every(desk).get(coin)
    old = stops.get(coin)
    if price is not None:
        if market is None:
            raise Refused("NO_SUCH_COIN")
        if not isinstance(price, (int, float)) or isinstance(price, bool) or not 0 < price < market["price"]:
            raise Refused("STOP_NOT_BELOW")
    elif old is None:
        return {"waits_until": None}
    looser = old is not None and (price is None or price < old["price"])
    if looser and now - old["set"] >= SECOND_THOUGHTS and (price is not None or coin in owned(desk)):
        old["wait"] = {"price": price, "at": now + DAY}
    elif price is None:
        del stops[coin]
    else:
        stops[coin] = {"price": price, "set": now, "seen": now, "hit": None}
    desk.put("stops", stops)
    return {"waits_until": now + DAY if (stops.get(coin) or {}).get("wait") else None}


def hit(desk: Desk, coin: str, price: float, now: int) -> bool:
    """Remember that the price has been at the stop. True the first time."""
    stops = known(desk, now)
    s = stops.get(coin)
    if not s or s["hit"] or price > s["price"]:
        return False
    s["hit"] = now
    desk.put("stops", stops)
    return True


def key(coin: str, s: Dict[str, Any]) -> str:
    return "own:%s:%d" % (coin, s["set"])


def check(desk: Desk, source: CoinbasePublic, now: int, deadline: Callable[[], bool]) -> List[Tuple[str, Dict[str, Any], float]]:
    """After a round of recording: the coins that have reached their stop since the last look, with the last price."""
    out, failures = [], 0
    for coin, s in known(desk, now).items():
        if s["hit"] or failures >= 3 or deadline():
            continue
        try:
            bars = [b for b in source.minutes(coin + "-USD", max(s["seen"], now - LOOK_BACK), now) if b.start >= s["set"] // 60 * 60 + 60]
            if not bars:                        # a quiet coin: nothing was traded, so nothing can have been sold either
                continue
        except DataError as e:
            failures += 1
            desk.log(now, coin, "STOP_NOT_CHECKED", str(e))
            continue
        if hit(desk, coin, min(b.low for b in bars), now):
            out.append((coin, s, bars[-1].close))
        else:
            stops = known(desk, now)
            if coin in stops:
                stops[coin]["seen"] = bars[-1].start
                desk.put("stops", stops)
    return out


def without(desk: Desk, now: int) -> List[str]:
    """Coins in the account that have no stop here and none in the journal. The largest first."""
    stops, every = known(desk, now), spot.every(desk)
    own = {e["coin"] for e in d.open_trades(desk) if d.is_spot(e) and e["money"] == "real"}
    return [c for c in owned(desk) if c not in stops and c not in own and c in every]


def offer(desk: Desk, now: int) -> List[str]:
    """Coins the owner should be asked about now. Each coin once."""
    bare, asked = without(desk, now), desk.get("stops.asked", [])
    fresh = [c for c in bare if c not in asked]
    if fresh:
        desk.put("stops.asked", sorted(set(asked) | set(fresh)))
    return fresh


def view(desk: Desk, now: int, live: bool) -> Dict[str, Any]:
    stops, every, mine, last = known(desk, now), spot.every(desk), owned(desk), spot.ends(desk)
    names = list(mine) + [c for c in stops if c not in mine]
    bare, rows = without(desk, now), []
    for coin in names:
        m, s = every.get(coin), stops.get(coin)
        value = (mine.get(coin) or {}).get("value")
        rows.append({"coin": coin, "name": m["name"] if m else "", "price": m["price"] if m else None, "value": value, "amount": (mine.get(coin) or {}).get("amount"), "stop": s, "owned": coin in mine,
                     "bare": coin in bare, "ends": last.get(coin), "falls": value * (1 - s["price"] / m["price"]) if s and m and value and s["price"] < m["price"] else None})
    return {"rows": rows, "bare": bare, "shares": SHARES, "live": live, "account": desk.get("account") is not None, "now": now}
