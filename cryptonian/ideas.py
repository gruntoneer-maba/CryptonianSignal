"""Ideas: why some coins could succeed, and what following them on paper would have brought. Not signals, and not tested.

The texts are in ideas.json, which is written by hand. The app carries a copy and looks once a day for a newer one in the
repository. What is followed on paper starts at the first price after the time in the text, so nobody can pick a better
moment afterwards. Once followed, a coin stays in the count, also if its text is removed.
"""
from __future__ import annotations

import json
import pkgutil
import re
from typing import Any, Callable, Dict, List, Optional

from . import spot
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError, seconds
from .desk import Desk
from .spikes import after_costs, book_cost

SOURCE = "https://raw.githubusercontent.com/gruntoneer-maba/CryptonianSignal/main/cryptonian/ideas.json"
GROUPS = ("picks", "new")
PARTS = ("what", "why", "against", "watch")
STAKE_USD = 100.0                 # made-up money in each coin
READ_EVERY, PRICE_EVERY, POINT_EVERY = DAY, HOUR - 60, 3 * HOUR
FIRST_LOOK = 28 * DAY             # before that, the result is noise
WINDOW = 299 * 60                 # as many one-minute candles as Coinbase gives at once


def parse(raw: Any) -> Dict[str, Any]:
    """Only plain texts and https links get through. Raises ValueError for anything else."""
    def text(x: Any, most: int) -> str:
        if not isinstance(x, str) or not x.strip() or len(x) > most:
            raise ValueError("not a text of at most %d characters" % most)
        return x

    def day(x: Any) -> str:
        if not re.fullmatch(r"20\d\d-\d\d-\d\d", text(x, 10)):
            raise ValueError("not a date")
        return x

    try:
        if raw["format"] != 1 or not 0 < len(raw["ideas"]) <= 60:
            raise ValueError("unknown format")
        out: List[Dict[str, Any]] = []
        for i in raw["ideas"]:
            if not re.fullmatch(r"[A-Z0-9]{1,20}", text(i["coin"], 20)) or i["group"] not in GROUPS or i["coin"] in [x["coin"] for x in out]:
                raise ValueError("bad coin or group")
            links = [[text(name, 80), text(url, 300)] for name, url in i["sources"]]
            if not links or any(not url.startswith("https://") for _, url in links):
                raise ValueError("bad source")
            out.append({"coin": i["coin"], "name": text(i["name"], 60), "group": i["group"], "written": day(i["written"]), "follow": int(seconds(text(i["follow"], 30))),
                        "sources": links, **{lang: {p: text(i[lang][p], 1500) for p in PARTS} for lang in ("en", "ro")}})
        return {"updated": day(raw["updated"]), "ideas": out}
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError("unexpected ideas: %r" % e) from e


def texts(desk: Desk) -> Dict[str, Any]:
    """The newest texts: those that came with the app, or those read since."""
    own, read = parse(json.loads(pkgutil.get_data(__package__, "ideas.json") or b"{}")), desk.get("ideas.texts")
    return read if read and read["updated"] >= own["updated"] else own


def update_texts(desk: Desk, source: CoinbasePublic, now: int) -> None:
    if now < desk.get("ideas.next", 0):
        return
    try:
        desk.put("ideas.texts", parse(source.page(SOURCE)))
        desk.put("ideas.next", now + READ_EVERY)
    except (DataError, ValueError) as e:
        desk.log(now, "SPOT", "IDEAS_FAILED", str(e))
        desk.put("ideas.next", now + 6 * HOUR)


# On paper --------------------------------------------------------------------------------------------
def first_price(source: CoinbasePublic, coin: str, at: int, now: int) -> Optional[float]:
    """The first price that was traded at or after `at`. Quiet coins may need a few hours for that."""
    for start in range(at, min(now, at + 2 * DAY), WINDOW + 60):
        bars = [b for b in source.minutes(coin + "-USD", start, min(now, start + WINDOW)) if b.start >= at]
        if bars:
            return bars[0].open
    return None


def update(desk: Desk, source: CoinbasePublic, now: int, deadline: Callable[[], bool]) -> None:
    """Called after each round of recording. Prices are read hourly, from the order book."""
    update_texts(desk, source, now)
    paper: Dict[str, Dict[str, Any]] = desk.get("ideas.paper", {})
    for i in texts(desk)["ideas"]:
        if i["coin"] not in paper and i["follow"] + 120 <= now:
            paper[i["coin"]] = {"group": i["group"], "at": i["follow"], "start": None, "btc": None, "price": None, "book": None, "ts": 0}
    bitcoin, failures = desk.get("ideas.btc", {"price": None, "book": None, "ts": 0}), 0
    for coin, p in [("BTC", bitcoin), *((c, p) for c, p in paper.items() if c != "BTC")]:
        if failures >= 3 or deadline():
            break
        if not paper or now - p["ts"] < PRICE_EVERY:
            continue
        try:
            if p is not bitcoin:
                p["start"] = p["start"] or first_price(source, coin, p["at"], now)
                p["btc"] = p["btc"] or first_price(source, "BTC", p["at"], now)
            bids, asks = source.book(coin + "-USD")
            if bids and asks:
                p.update(price=(max(b[0] for b in bids) + min(a[0] for a in asks)) / 2, ts=now)
                cost = book_cost(bids, asks, STAKE_USD)
                p["book"] = p["book"] if cost is None else cost
            failures = 0
        except DataError as e:           # also when Coinbase has stopped trading the coin: then the last price stays, with its time
            failures += 1
            desk.log(now, coin, "IDEA_PRICE_FAILED", str(e))
    desk.put("ideas.paper", paper)
    desk.put("ideas.btc", bitcoin)
    line, total = desk.get("ideas.line", []), group(desk, "picks", now)
    if total["result"] is not None and (not line or now - line[-1][0] >= POINT_EVERY):
        fee = spot.fee(desk)["share"]
        line = line or [[total["at"], after_costs(0.0, total["book"], fee), after_costs(0.0, bitcoin["book"], fee)]]
        line.append([now, total["result"], total["btc"]])
        desk.put("ideas.line", line if len(line) <= 800 else line[:-200:2] + line[-200:])


def result(desk: Desk, coin: str) -> Optional[Dict[str, Any]]:
    """What a purchase at the start would be worth if sold now, both fees and the order book paid. The same for bitcoin."""
    p, b, fee = desk.get("ideas.paper", {}).get(coin), desk.get("ideas.btc") or {}, spot.fee(desk)["share"]
    if p is None:
        return None
    known, compared = p["start"] and p["price"] and p["book"] is not None, p["btc"] and b.get("price") and b.get("book") is not None
    return dict(p, result=after_costs(p["price"] / p["start"] - 1, p["book"], fee) if known else None, bitcoin=after_costs(b["price"] / p["btc"] - 1, b["book"], fee) if compared else None)


def group(desk: Desk, name: str, now: int) -> Dict[str, Any]:
    """The same amount in every coin of a group, against the same amounts put into bitcoin at the same moments."""
    all_ = [result(desk, c) for c, p in desk.get("ideas.paper", {}).items() if p["group"] == name]
    whole = bool(all_) and all(r["result"] is not None and r["bitcoin"] is not None for r in all_)

    def mean(k: str) -> Optional[float]:
        return sum(r[k] for r in all_) / len(all_) if whole else None

    at = min((r["at"] for r in all_), default=None)
    return {"n": len(all_), "at": at, "result": mean("result"), "btc": mean("bitcoin"), "book": mean("book"), "ahead": sum(r["result"] > r["bitcoin"] for r in all_) if whole else None,
            "early": at is not None and now < at + FIRST_LOOK, "first_look": at and at + FIRST_LOOK}
