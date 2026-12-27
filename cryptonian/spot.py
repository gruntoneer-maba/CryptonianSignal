"""Coinbase spot: which coins are worth watching, and what a trade in them costs. Never places orders.

The list is made by rule, so a coin comes and goes with its trading. Prices are those of the dollar pair; Coinbase fills
its USDC pair from the same order book.
"""
from __future__ import annotations

import datetime as dt
import re
from typing import Any, Callable, Dict, List, Optional, Sequence

from zoneinfo import ZoneInfo

from . import desk as d
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError, seconds
from .desk import Desk
from .spikes import EXITS, RULES, at_most, book_cost, first_stop

# Coins tied to a currency, to gold or to another coin. They don't spike by themselves.
TIED = frozenset("USDC USDT DAI USDS USD1 PYUSD EURC AUDD GUSD PAX USDP RLUSD USDE FDUSD TUSD EURT CADC XSGD PAXG XAUT CBETH CBBTC WBTC LSETH MSOL JITOSOL WRON WETH STETH".split())
TIED_NAME = re.compile(r"\b(wrapped|staked)\b.*\b(BTC|ETH|SOL|bitcoin|ether(eum)?|solana)\b|\bdollar\b|\beuro\b", re.I)
TRIAL_USD = 250.0              # the size of the trade whose cost is shown
DEAR = 0.005                   # a coin whose order book takes more than this from a small round trip is called costly
FEE = 0.005                    # taker fee until the owner's key shows their own. From secondary sources, December 2026.
ROW = ("coin", "name", "price", "day_usd", "change", "since", "limit_only")       # what is kept of each pair, watched or not
RISEN = 12                     # how many of the day's largest rises are kept, watched or not
LIST_EVERY, COSTS_EVERY, NOTICES_EVERY = HOUR, 6 * HOUR, 6 * HOUR


def pairs(products: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The dollar pairs that can be traded, however quiet, the busiest first."""
    out = []
    for p in products:
        coin, name = p.get("base_currency_id"), p.get("base_name") or ""
        if (p.get("quote_currency_id") != "USD" or p.get("status") != "online" or not re.fullmatch(r"[A-Z0-9]{1,20}", coin or "")
                or any(p.get(k) for k in ("trading_disabled", "is_disabled", "cancel_only", "post_only", "auction_mode", "view_only"))
                or coin in TIED or TIED_NAME.search(name)):
            continue
        try:
            price, usd, change = float(p["price"]), float(p["approximate_quote_24h_volume"]), float(p["price_percentage_change_24h"] or 0) / 100
            since = seconds(p["new_at"])
        except (KeyError, TypeError, ValueError):
            continue
        if price > 0:
            out.append({"coin": coin, "name": name, "price": price, "day_usd": usd, "change": change, "since": since, "limit_only": bool(p.get("limit_only"))})
    return sorted(out, key=lambda c: (-c["day_usd"], c["coin"]))


def coins(products: Sequence[Dict[str, Any]], now: int = 0) -> List[Dict[str, Any]]:
    """Those that are traded enough to be watched."""
    return [c for c in pairs(products) if c["day_usd"] >= RULES.least_day_usd]


def update_list(desk: Desk, source: CoinbasePublic, now: int) -> bool:
    try:
        products, known = source.spot(), desk.get("spot.list")
        joined = {c["coin"]: c.get("joined", 0) for c in known["coins"]} if known else None
        every = pairs(products)
        listed = [dict(c, joined=0 if joined is None else joined.get(c["coin"], now)) for c in every if c["day_usd"] >= RULES.least_day_usd]
        risen = sorted((c for c in every if c["change"] >= RULES.rise), key=lambda c: -c["change"])[:RISEN]
        desk.put("spot.list", {"ts": now, "coins": listed, "risen": [{k: c[k] for k in ("coin", "change", "day_usd")} for c in risen]})
        desk.put("spot.all", {"ts": now, "coins": [[c[k] for k in ROW] for c in every]})
        return True
    except DataError as e:
        desk.log(now, "SPOT", "SPOT_LIST_FAILED", str(e))
        return False


def every(desk: Desk) -> Dict[str, Dict[str, Any]]:
    """All dollar pairs at the last hourly reading, the busiest first."""
    return {c[0]: dict(zip(ROW, c)) for c in (desk.get("spot.all") or {"coins": []})["coins"]}


# Coins that Coinbase will stop trading ---------------------------------------------------------------
MONTHS = "January February March April May June July August September October November December".split()
LAST_DAY = re.compile(r"suspend trading\b.{0,400}?\bon (\d{1,2}) (%s),? (\d{4})(?:,? on or around (\d{1,2}) ?(AM|PM) ET)?" % "|".join(MONTHS), re.S)


def endings(notices: Sequence[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """For each coin whose dollar pair Coinbase says it will suspend: when, if it gives a date, and the notice itself.

    The limit_only mark of a product is not enough: Coinbase also sets it for other reasons.
    """
    found: Dict[str, Dict[str, Any]] = {}
    for n in notices:                                          # the newest first
        name = str(n.get("name"))
        if not name.startswith("Upcoming Trading Suspension"):
            continue
        at = None
        for m in filter(None, (LAST_DAY.search(str(u.get("body"))) for u in n.get("incident_updates") or ())):
            hour = int(m[4]) % 12 + (12 if m[5] == "PM" else 0) if m[4] else 12
            try:
                at = int(dt.datetime(int(m[3]), MONTHS.index(m[2]) + 1, int(m[1]), hour, tzinfo=ZoneInfo("America/New_York")).timestamp())
            except ValueError:                                 # 31 February
                continue
            break
        for coin in re.findall(r"\b([A-Z0-9]{1,20})-USD\b", name):
            found.setdefault(coin, {"at": at, "link": n.get("shortlink")})
    return found


def update_endings(desk: Desk, source: CoinbasePublic, now: int) -> None:
    """Only the newest notices are on the page, so older ones are kept until a month after their date."""
    known = desk.get("spot.ends") or {"ts": 0, "coins": {}}
    if now - known["ts"] < NOTICES_EVERY:
        return
    try:
        coins_ = dict(known["coins"], **endings(source.notices()))
    except DataError as e:
        desk.log(now, "SPOT", "NOTICES_FAILED", str(e))
        return
    desk.put("spot.ends", {"ts": now, "coins": {k: v for k, v in coins_.items() if v["at"] is None or v["at"] > now - 30 * DAY}})


def ends(desk: Desk) -> Dict[str, Dict[str, Any]]:
    return (desk.get("spot.ends") or {"coins": {}})["coins"]


def update(desk: Desk, source: CoinbasePublic, now: int, deadline: Callable[[], bool]) -> None:
    """Called after each round of recording. The list is read hourly, the order books every six hours."""
    known = desk.get("spot.list")
    if not known or now - known["ts"] >= LIST_EVERY - 60 or desk.get("spot.all") is None:
        update_list(desk, source, now)
        known = desk.get("spot.list")
    update_endings(desk, source, now)
    costs, failures = desk.get("spot.costs", {}), 0
    watched = [c["coin"] for c in known["coins"]] if known else []
    for coin in watched:
        if failures >= 3 or deadline():
            break
        if now - costs.get(coin, {"ts": 0})["ts"] < COSTS_EVERY:
            continue
        try:
            bids, asks = source.book(coin + "-USD")
            costs[coin] = {"ts": now, "share": book_cost(bids, asks, TRIAL_USD)}
        except DataError as e:
            failures += 1
            desk.log(now, coin, "SPOT_BOOK_FAILED", str(e))
    desk.put("spot.costs", {k: v for k, v in costs.items() if now - v["ts"] < 7 * DAY})


def why_not_told(desk: Desk, now: float, watched_all_day: bool) -> List[Dict[str, Any]]:
    """The largest rises of the last day, and for each the alert it caused or the reason that there was none."""
    known, near = desk.get("spot.list") or {}, desk.get("spot.near", {})
    listed, told = {c["coin"]: c for c in known.get("coins", ())}, {s["coin"]: s["ts"] for s in reversed(desk.spikes(int(now) - DAY, 500))}
    out, last = [], ends(desk)
    for r in known.get("risen", ()):
        coin, miss, joined = r["coin"], near.get(r["coin"]), (listed.get(r["coin"]) or {}).get("joined", 0)
        if coin in told:
            why: Dict[str, Any] = {"why": "TOLD", "ts": told[coin]}
        elif not tradable(desk, coin):
            why = {"why": "BARRED"}
        elif miss and now - miss["ts"] < DAY:
            why = dict(miss, why="FEW")
        elif coin not in listed:
            why = {"why": "THIN"}
        elif not watched_all_day:
            why = {"why": "AWAY"}
        elif now - joined < DAY:
            why = {"why": "JOINED", "ts": joined}
        else:
            why = {"why": "SLOW"}
        out.append(dict(r, ends=last.get(coin), **why))
    return out


# What the owner may do ---------------------------------------------------------------------------------
def fee(desk: Desk) -> Dict[str, Any]:
    """The fee for each side, and whether Coinbase itself named it for this account."""
    own = ((desk.get("account") or {}).get("spot") or {}).get("fee")
    return {"share": FEE if own is None else own, "own": own is not None}


def sold_in(desk: Desk, coin: str) -> Optional[List[str]]:
    """The currencies the owner's account may trade this coin in. None if not known."""
    products = ((desk.get("account") or {}).get("spot") or {}).get("products")
    return None if products is None else products.get(coin, [])


def tradable(desk: Desk, coin: str) -> bool:
    return sold_in(desk, coin) != []


def money(desk: Desk, now: int, which: str) -> Dict[str, Optional[float]]:
    """What the risk is measured against, and what may still go into spot, in dollars.

    Every coin that is held counts as one bet, futures included, so their risk is taken off first.
    """
    s, fx = desk.settings(now), desk.get("eurusd")
    budget = s["spot_budget_usd"]
    held = [e for e in d.open_trades(desk) if e["money"] == which]
    equity = s["equity_eur"] * fx["rate"] if which == "real" and s["equity_eur"] and fx else budget
    return {"budget": budget, "room": None if budget is None else max(0.0, budget - sum(d.cost_of(e) for e in held if d.is_spot(e))),
            "risk": None if equity is None else max(0.0, s["risk_per_trade"] * equity - sum(d.risk_of(e) for e in held if e["direction"] > 0))}


def most(desk: Desk, now: int, which: str, book: float, exit_rule: str) -> Optional[float]:
    """The largest purchase that the owner's own limits allow. None until they have entered a budget."""
    m = money(desk, now, which)
    if m["room"] is None or m["risk"] is None:
        return None
    return at_most(m["risk"], m["room"], 1 - first_stop(1.0, EXITS[exit_rule]), book, fee(desk)["share"])
