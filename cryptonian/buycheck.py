"""A last look at a spot coin before the owner buys it: what it costs, whether it can be sold again, and what has already happened.

`refresh` asks Coinbase for the order book and thirty days of candles and keeps them. `answer` then works offline, so the
owner can try other amounts and stops at once. It lists what speaks against a purchase. It never says that one is a good idea.
"""
from __future__ import annotations

import re
import time
from statistics import median
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import spot
from .bars import DAY, HOUR, Bar
from .coinbase import CoinbasePublic, DataError
from .contracts import CONTRACTS
from .desk import Desk, Refused
from .phone import Connection
from .spikes import RULES, after_costs, at_most, book_cost, break_even

Book = Sequence[Tuple[float, float]]
DAYS = 30
NEAR = 0.01                    # buyers this close to the price are counted
EASY = 10                      # they should want this many times the amount
RAN_DAY, RAN_WEEK = 0.10, 0.25 # a rise that is worth a warning
YOUNG = 30 * DAY
JUMP = 0.30                    # a fall through the stop, as in the stress tests of the futures
STOPS = (0.05, 0.10, 0.20)
# What speaks against buying, the worst first. The first group is a reason to stop, the second to think again.
BAD = ("BARRED", "ENDS", "HALT", "HARD_TO_SELL", "OVER_LIMIT")
WARN = ("COSTLY", "RAN", "TIGHT_STOP", "YOUNG", "LIMIT_ONLY")


def buyers(bids: Book, middle: float) -> Tuple[float, bool]:
    """Dollars that buyers offer within 1% of the price, and whether the book shows all of them."""
    near = [p * n for p, n in bids if p >= middle * (1 - NEAR)]
    return sum(near), len(near) < len(bids)


def past(bars: Sequence[Bar], price: float, now: int) -> Dict[str, Any]:
    """Where the price came from. None where there is no candle that old."""
    def change(ago: int) -> Optional[float]:
        old = [b for b in bars if b.start + HOUR <= now - ago]
        return price / old[-1].close - 1 if old and now - ago - old[-1].start <= max(DAY, ago // 4) else None

    days: Dict[int, List[Bar]] = {}
    for b in bars:
        days.setdefault(b.start // DAY, []).append(b)
    ranges = [max(b.high for b in day) / min(b.low for b in day) - 1 for day in days.values() if len(day) >= 6]
    return {"day": change(DAY), "week": change(7 * DAY), "month": change(DAYS * DAY - 2 * DAY), "low": min([price] + [b.low for b in bars]), "high": max([price] + [b.high for b in bars]),
            "usual": median(ranges) if len(ranges) >= 5 else None, "day_usd": sum(b.volume * b.close for b in bars if b.start >= now - DAY), "since": bars[0].start if bars else None}


def read(desk: Desk, source: CoinbasePublic, coin: str, now: int) -> None:
    if not re.fullmatch(r"[A-Z0-9]{1,20}", coin) or coin not in spot.every(desk):
        raise Refused("NO_SUCH_COIN")
    bids, asks = source.book(coin + "-USD")
    if not bids or not asks:
        raise DataError("empty order book for " + coin)
    price = (max(b[0] for b in bids) + min(a[0] for a in asks)) / 2
    hour = now // HOUR * HOUR
    desk.put("check", {"coin": coin, "ts": now, "price": price, "bids": bids, "asks": asks, "past": past(source.candles(coin + "-USD", hour - DAYS * DAY, hour), price, now)})


def answer(desk: Desk, coin: str, usd: Any, stop: Any, now: int, halt: Optional[str]) -> Dict[str, Any]:
    c = spot.every(desk).get(coin)
    if c is None:
        raise Refused("NO_SUCH_COIN")
    if not isinstance(usd, (int, float)) or isinstance(usd, bool) or not 0 < usd < 1e9:
        raise Refused("BAD_AMOUNT")
    if stop not in STOPS:
        raise Refused("BAD_ENTRY")
    head = {"coin": coin, "name": c["name"], "futures": coin in CONTRACTS, "stops": STOPS, "stop": stop, "usd": usd, "now": now}
    x = desk.get("check")
    if not x or x["coin"] != coin:
        return dict(head, seen=None)
    fee, fx, ends, sold_in = spot.fee(desk), desk.get("eurusd"), spot.ends(desk).get(coin), spot.sold_in(desk, coin)
    book, m = book_cost(x["bids"], x["asks"], usd), spot.money(desk, now, "real")
    share = 0.0 if book is None else book
    near, whole = buyers(x["bids"], x["price"])
    lost = usd * -after_costs(-stop, share, fee["share"])
    most = None if m["room"] is None or m["risk"] is None else at_most(m["risk"], m["room"], stop, share, fee["share"])
    fees = usd * -after_costs(0.0, 0.0, fee["share"])
    run, thin = x["past"], x["past"]["day_usd"] < RULES.least_day_usd
    ease = "HARD" if book is None or near < usd else "EASY" if near >= EASY * usd and share <= spot.DEAR and not thin else "COSTLY"
    met = {
        "BARRED": sold_in == [], "ENDS": ends is not None, "HALT": halt is not None, "HARD_TO_SELL": ease == "HARD", "OVER_LIMIT": most is not None and usd > most * 1.0001,
        "COSTLY": ease == "COSTLY", "RAN": (run["day"] or 0) >= RAN_DAY or (run["week"] or 0) >= RAN_WEEK, "TIGHT_STOP": run["usual"] is not None and stop < run["usual"],
        "YOUNG": run["since"] is None or now - max(run["since"], c["since"]) < YOUNG - 2 * DAY, "LIMIT_ONLY": bool(c["limit_only"])}
    return dict(head, seen=x["ts"], price=x["price"], spread=min(a[0] for a in x["asks"]) / max(b[0] for b in x["bids"]) - 1, fee=fee, fees=fees, book=None if book is None else usd * book * (1 - fee["share"]) / (1 + fee["share"]),
                cost=None if book is None else usd * -after_costs(0.0, book, fee["share"]), even=None if book is None else break_even(book, fee["share"]),
                near=near, near_whole=whole, near_share=NEAR, ease=ease, thin=thin, past=run, stop_price=x["price"] * (1 - stop), lost=lost, lost_eur=lost / fx["rate"] if fx else None,
                jump=JUMP, jump_lost=usd * -after_costs(-JUMP, share, fee["share"]), most=most, budget=m["budget"], halt=halt, ends=ends, sold_in=sold_in,
                bad=[k for k in BAD if met[k]], warn=[k for k in WARN if met[k]])


def refresh(desk_path: str, coin: str) -> str:
    """What the app calls when the screen opens. Returns "" or a code."""
    connection, desk = Connection(), Desk(desk_path)
    try:
        read(desk, CoinbasePublic(connection, attempts=2), coin, int(time.time()))
        return ""
    except Refused as e:
        return str(e)
    except DataError:
        return "CHECK_FAILED"
    finally:
        connection.close()
        desk.close()
