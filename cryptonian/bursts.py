"""Unusually large trading: what each watched coin traded in the last five minutes, beside its own usual five minutes.

NOT TESTED. Nobody has checked whether buying or selling after such a burst earns anything. Both backtests that came close, buying
after a jump with high volume, lost money. So this is market information, never a signal. Large trading says that something is
going on, not which way the price goes next: heavy selling looks the same, so the price change always stands beside it.

"Usual" is an average five minutes of the last 24 hours, the same measure as for spikes. The trading day has busy hours, so many
coins are above their average in the American afternoon.
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable, Dict, Sequence

from . import spot
from .bars import HOUR, Bar
from .coinbase import CoinbasePublic, DataError
from .desk import Desk
from .phone import Connection
from .spikes import MINUTE, RULES, usual

WINDOW = RULES.window
UNUSUAL = 10.0                 # times the usual. From here on the list calls it unusual.
LEAST_USD = RULES.least_usd    # and at least this much, or a single order in a quiet coin would look like news
QUIET = 6 * HOUR               # one alert for each coin in this time
LOOK_BACK = HOUR               # far enough to find the last price before the window in a quiet coin
SETTLED = 5                    # seconds until Coinbase's candle of a finished minute is complete
FRESH = 30                     # a list this young is not read again
PACE = 0.125                   # seconds from one request to the next: Coinbase allows ten a second, and the recording needs some of them
LONGEST = 45.0                 # for one reading of all coins
_reading = threading.Lock()


def measure(bars: Sequence[Bar], start: int, end: int, day_usd: float) -> Dict[str, Any]:
    """The minutes from `start` up to `end`, against a coin that trades `day_usd` in a day."""
    inside, earlier = [b for b in bars if start <= b.start < end], [b for b in bars if b.start < start]
    usd = sum(b.volume * (b.low + b.high) / 2 for b in inside)
    before = earlier[-1].close if earlier else inside[0].open if inside else None
    price = inside[-1].close if inside else before
    return {"usd": usd, "times": usd / usual(day_usd), "before": before, "price": price, "change": price / before - 1 if before else None}


def scan(desk: Desk, source: CoinbasePublic, now: float, deadline: Callable[[], bool],
         clock: Callable[[], float] = time.monotonic, sleep: Callable[[float], None] = time.sleep) -> bool:
    """Reads the last five whole minutes of every watched coin. False if there was nothing to read or Coinbase did not answer."""
    end = int(now - SETTLED) // MINUTE * MINUTE
    coins = [c for c in (desk.get("spot.list") or {"coins": []})["coins"] if spot.tradable(desk, c["coin"])]
    rows, failures, following = [], 0, clock()
    for c in coins:
        if failures >= 3 or deadline():
            break
        sleep(max(0.0, following - clock()))
        following = clock() + PACE
        try:
            bars = source.minutes(c["coin"] + "-USD", end - WINDOW - LOOK_BACK, end - 1)
        except DataError as e:
            failures += 1
            desk.log(int(now), c["coin"], "VOLUME_NOT_READ", str(e))
            continue
        rows.append(dict(measure(bars, end - WINDOW, end, c["day_usd"]), coin=c["coin"], name=c["name"]))
    if rows:
        desk.put("bursts", {"ts": end, "missed": len(coins) - len(rows), "rows": sorted(rows, key=lambda r: -r["times"])})
    return bool(rows)


def view(desk: Desk) -> Dict[str, Any]:
    known, ends = desk.get("bursts"), spot.ends(desk)
    if not known:
        return {"ts": None, "missed": 0, "rows": [], "unusual": 0}
    rows = [dict(r, unusual=r["times"] >= UNUSUAL and r["usd"] >= LEAST_USD, ends=ends.get(r["coin"])) for r in known["rows"]]
    rows.sort(key=lambda r: not r["unusual"])          # still by size inside each part
    return {"ts": known["ts"], "missed": known["missed"], "rows": rows, "unusual": sum(r["unusual"] for r in rows)}


def refresh(desk_path: str) -> str:
    """What the app calls when the screen opens. It asks for each coin once, so it takes ten seconds or more. Returns "" or a code."""
    with _reading:
        connection, desk, began = Connection(timeout=10), Desk(desk_path), time.monotonic()
        try:
            source = CoinbasePublic(connection, attempts=2)
            now = source.time()                        # Coinbase's clock: the phone's own may be wrong
            if now - (desk.get("bursts") or {"ts": 0})["ts"] < MINUTE + FRESH:
                return ""
            if desk.get("spot.list") is None and not spot.update_list(desk, source, int(now)):
                return "VOLUME_FAILED"
            return "" if scan(desk, source, now, lambda: time.monotonic() - began > LONGEST) else "VOLUME_FAILED"
        except DataError:
            return "VOLUME_FAILED"
        finally:
            connection.close()
            desk.close()
