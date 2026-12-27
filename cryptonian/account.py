"""The owner's own Coinbase account, read with a key that may only look.

This module can only read. It asks for seven addresses with GET, and before every reading it asks Coinbase what the key
may do. A key that could trade or move money is refused and forgotten. The key itself stays on the Java side of the app
(CoinbaseKey.java), which signs one short-lived token for each request and only for those same seven addresses.

Whether Coinbase answers these requests for a futures account in Ireland is not documented. What it does not show is
reported as not shown, never guessed.
"""
from __future__ import annotations

import datetime as dt
import gzip
import http.client
import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Callable, Dict, List, Mapping, NamedTuple, Optional, Tuple

from . import desk as d
from .bars import DAY, HOUR
from .coinbase import seconds
from .contracts import CONTRACTS
from .desk import Desk
from .funding import funding_cash
from .store import Store

BASE = "https://api.coinbase.com/api/v3/brokerage/"
PATHS = ("key_permissions", "accounts", "cfm/balance_summary", "cfm/positions", "orders/historical/fills", "products", "transaction_summary")
CASH = {"EUR": "EUR", "EURC": "EUR", "USD": "USD", "USDC": "USD"}      # stablecoins are counted at one euro or one dollar
COIN_OF = {spec.product_id: coin for coin, spec in CONTRACTS.items()}
EVERY = HOUR
FIRST_LOOK = 365 * DAY
WITHOUT_PROOF = 89 * DAY       # EU rules let a bank or broker ask for extra proof before it shows older history; Coinbase's limit is not documented
PAGES = 50


class Trouble(Exception):
    """The message is a code that the screens translate."""


class Fill(NamedTuple):
    id: str
    order: str
    product: str
    ts: int
    side: int            # 1 is a purchase, -1 a sale
    contracts: int
    price: float
    fee: float


Token = Callable[[str], str]
Send = Callable[[str, str], Any]


class _NoDetours(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the token to another address."""

    def redirect_request(self, *a: Any) -> None:
        return None


_open = urllib.request.build_opener(_NoDetours).open


def send(url: str, token: str) -> Any:
    request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token, "User-Agent": "research-client", "Cache-Control": "no-cache",
                                                   "Accept-Encoding": "gzip"})
    with _open(request, timeout=20) as r:
        body = r.read()
        return json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)


class Reader:
    def __init__(self, token: Token, transport: Send = send):
        self._token, self._send = token, transport

    def get(self, path: str, **params: Any) -> Dict[str, Any]:
        if path not in PATHS:
            raise ValueError(path)
        url = BASE + path + ("?" + urllib.parse.urlencode(params, doseq=True) if params else "")
        try:
            reply = self._send(url, self._token(path))
        except urllib.error.HTTPError as e:
            raise Trouble("ACCOUNT_KEY_REFUSED" if e.code == 401 else "ACCOUNT_BUSY" if e.code == 429 or e.code >= 500 else "ACCOUNT_NOT_SHOWN_%d" % e.code) from None
        except (OSError, http.client.HTTPException):
            raise Trouble("ACCOUNT_NO_CONNECTION") from None
        except ValueError:
            raise Trouble("ACCOUNT_STRANGE_REPLY") from None
        if not isinstance(reply, dict):
            raise Trouble("ACCOUNT_STRANGE_REPLY")
        return reply

    def check_rights(self) -> None:
        """Only a key that Coinbase itself calls view-only passes. No answer is not a yes."""
        r = self.get("key_permissions")
        if r.get("can_trade") is True or r.get("can_transfer") is True:
            raise Trouble("KEY_CAN_TRADE")
        if r.get("can_trade") is not False or r.get("can_transfer") is not False:
            raise Trouble("KEY_RIGHTS_UNKNOWN")
        if r.get("can_view") is not True:
            raise Trouble("KEY_CANNOT_VIEW")

    def spot_account(self) -> Tuple[List[Tuple[str, float]], List[Tuple[str, float]]]:
        """Money and coins in the spot account, orders that wait included. Money in the futures account is reported separately, so it is left out here."""
        found: Dict[str, float] = {}
        cursor = ""
        for _ in range(PAGES):
            r = self.get("accounts", limit=250, **({"cursor": cursor} if cursor else {}))
            for a in r.get("accounts") or ():
                if a.get("currency") and a.get("platform") in (None, "ACCOUNT_PLATFORM_UNSPECIFIED", "ACCOUNT_PLATFORM_CONSUMER"):
                    amount = _amount(a.get("available_balance"))[0] + _amount(a.get("hold"))[0]
                    found[a["currency"]] = found.get(a["currency"], 0.0) + amount
            cursor = r.get("cursor") or ""
            if not (r.get("has_next") and cursor):
                break
        held = sorted((k, v) for k, v in found.items() if v)
        return [x for x in held if x[0] in CASH], [x for x in held if x[0] not in CASH]

    def prices(self, coins: List[str]) -> Dict[str, Tuple[float, str]]:
        """The last price of each coin and its currency. A coin that Coinbase does not price in dollars or euros is left out."""
        found: Dict[str, Tuple[float, str]] = {}
        for i in range(0, len(coins), 50):
            pairs = [c + "-" + q for c in coins[i:i + 50] for q in ("USD", "EUR")]
            rows = self.get("products", product_type="SPOT", product_ids=pairs).get("products")
            if not isinstance(rows, list):
                raise Trouble("ACCOUNT_STRANGE_REPLY")
            for p in rows:
                coin, _, currency = str(p.get("product_id")).rpartition("-")
                if p.get("product_id") in pairs and p.get("price") not in (None, "") and _number(p["price"]) > 0 and (currency == "USD" or coin not in found):
                    found[coin] = (_number(p["price"]), currency)
        return found

    def futures(self) -> Optional[Dict[str, Any]]:
        b = self.get("cfm/balance_summary").get("balance_summary")
        if not b:
            return None
        cash, currency = _amount(b.get("cfm_usd_balance"))
        return {"currency": currency or "USD", "cash": cash, **{k: _amount(b.get(name))[0] for k, name in (
            ("open_result", "unrealized_pnl"), ("margin", "initial_margin"), ("available", "available_margin"),
            ("buffer", "liquidation_buffer_amount"), ("funding", "funding_pnl"))}}

    def positions(self) -> List[Dict[str, Any]]:
        out = []
        for p in self.get("cfm/positions").get("positions") or ():
            side = {"LONG": 1, "SHORT": -1}.get(str(p.get("side", "")).rsplit("_", 1)[-1])
            if side is None:
                raise Trouble("ACCOUNT_STRANGE_REPLY")
            out.append({"product": p.get("product_id"), "coin": COIN_OF.get(p.get("product_id")), "direction": side, "contracts": _number(p.get("number_of_contracts")),
                        "entry": _number(p.get("avg_entry_price")), "price": _number(p.get("current_price")), "result": _number(p.get("unrealized_pnl"))})
        return sorted(out, key=lambda x: str(x["product"]))

    def spot_fee(self) -> float:
        """The share that Coinbase takes from this account when an order is filled at once."""
        tier = self.get("transaction_summary", product_type="SPOT").get("fee_tier")
        fee = _number(tier.get("taker_fee_rate")) if isinstance(tier, dict) else -1.0
        if not 0 <= fee < 0.1:
            raise Trouble("ACCOUNT_STRANGE_REPLY")
        return fee

    def spot_products(self) -> Dict[str, List[str]]:
        """For each coin, the currencies this account may trade it in."""
        found: Dict[str, List[str]] = {}
        for p in self.get("products", product_type="SPOT", get_tradability_status="true").get("products") or ():
            if p.get("view_only") is False and not p.get("trading_disabled") and p.get("quote_currency_id") in CASH:
                found.setdefault(p["base_currency_id"], []).append(p["quote_currency_id"])
        if not found:
            raise Trouble("ACCOUNT_STRANGE_REPLY")
        return {k: sorted(v) for k, v in sorted(found.items())}

    def fills(self, since: int, now: int) -> Tuple[List[Fill], int, bool]:
        """Trades in futures. Also how many could not be used, and whether Coinbase kept older ones back."""
        found, odd, wants_proof = self._fills(since)
        if wants_proof and since < now - WITHOUT_PROOF:
            found, odd, again = self._fills(now - WITHOUT_PROOF)
            if again and not found:
                raise Trouble("ACCOUNT_WANTS_PROOF")
            return found, odd, True
        if wants_proof and not found:
            raise Trouble("ACCOUNT_WANTS_PROOF")
        return found, odd, wants_proof

    def _fills(self, since: int) -> Tuple[List[Fill], int, bool]:
        found: Dict[str, Fill] = {}
        odd, cursor, proof = 0, "", False
        for _ in range(PAGES):
            r = self.get("orders/historical/fills", product_types="FUTURE", start_sequence_timestamp=_iso(since), limit=100, **({"cursor": cursor} if cursor else {}))
            proof = proof or r.get("proof_token_required") is True
            rows = r.get("fills") or ()
            for row in rows:
                f = _fill(row)
                if f:
                    found[f.id] = f
                else:
                    odd += 1
            before, cursor = cursor, r.get("cursor") or ""
            if not rows or not cursor or cursor == before:
                return list(found.values()), odd, proof
        raise Trouble("ACCOUNT_TOO_MANY_TRADES")      # half a history would give wrong results


def _number(x: Any) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        raise Trouble("ACCOUNT_STRANGE_REPLY") from None
    if not abs(v) < 1e15:
        raise Trouble("ACCOUNT_STRANGE_REPLY")
    return v


def _amount(x: Any) -> Tuple[float, str]:
    return (_number(x["value"]), x.get("currency") or "") if isinstance(x, dict) and x.get("value") not in (None, "") else (0.0, "")


def _iso(ts: int) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fill(r: Mapping[str, Any]) -> Optional[Fill]:
    """One trade in a contract the app knows. Corrections and other products are left out and counted."""
    try:
        size, side = float(r["size"]), {"BUY": 1, "SELL": -1}[r["side"]]
        if r["product_id"] not in COIN_OF or r.get("trade_type", "FILL") != "FILL" or r.get("size_in_quote") or size != int(size) or size < 1:
            return None
        f = Fill(str(r["entry_id"]), str(r.get("order_id") or ""), r["product_id"], int(seconds(r["trade_time"][:19])), side, int(size), float(r["price"]), float(r.get("commission") or 0))
    except (KeyError, TypeError, ValueError):
        return None
    return f if f.id and 0 < f.price < 1e12 and abs(f.fee) < 1e9 else None


# Trades from fills -----------------------------------------------------------------------------------
class _Leg:
    def __init__(self) -> None:
        self.contracts, self.value = 0, 0.0

    def add(self, contracts: int, price: float) -> None:
        self.contracts, self.value = self.contracts + contracts, self.value + contracts * price

    @property
    def price(self) -> float:
        return self.value / self.contracts


def trades(fills: List[Fill], held: Optional[Mapping[str, int]] = None) -> Tuple[List[Dict[str, Any]], List[str]]:
    """Whole trades, from the first contract until none is left, and the coins whose first trade began before these fills.

    `held` is what Coinbase says is held now. The difference with the fills is what was held before the first one.
    """
    out: List[Dict[str, Any]] = []
    cut = set()
    for product in sorted({f.product for f in fills}):
        mine = sorted((f for f in fills if f.product == product), key=lambda f: (f.ts, f.id))
        position = (held.get(product, 0) - sum(f.side * f.contracts for f in mine)) if held is not None else 0
        if position:
            cut.add(COIN_OF[product])
        trade: Optional[Dict[str, Any]] = None
        for f in mine:
            left = f.contracts
            while left:
                if position == 0:
                    trade = {"key": f.id if left == f.contracts else f.id + "+", "coin": COIN_OF[product], "direction": f.side, "opened": f.ts, "closed": None,
                             "in": _Leg(), "out": _Leg(), "fees": 0.0, "orders": {f.order}, "averaged": False}
                    out.append(trade)
                opening = position * f.side >= 0
                n = left if opening else min(left, abs(position))
                if trade:
                    if opening and trade["in"].contracts and f.order not in trade["orders"]:
                        trade["averaged"] = trade["averaged"] or (f.price - trade["in"].price) * f.side < 0
                        trade["orders"].add(f.order)
                    trade["in" if opening else "out"].add(n, f.price)
                    trade["fees"] += f.fee * n / f.contracts
                position += f.side * n
                left -= n
                if position == 0:
                    if trade:
                        trade["closed"] = f.ts
                    trade = None
    done = []
    for t in out:
        a, b = t.pop("in"), t.pop("out")
        del t["orders"]
        done.append(dict(t, contracts=a.contracts if t["closed"] else a.contracts - b.contracts, entry=a.price, exit=b.price if t["closed"] else None))
    return sorted(done, key=lambda t: (t["opened"], t["key"])), sorted(cut)


def funding_paid(rates: Mapping[int, float], t: Mapping[str, Any]) -> Optional[float]:
    """Dollars, from the rates this phone recorded. None if it did not record every hour of the trade."""
    hours = range(t["opened"] // HOUR * HOUR + HOUR, t["closed"] + 1, HOUR)
    if any(h not in rates for h in hours):
        return None
    return -sum(funding_cash(CONTRACTS[t["coin"]], t["direction"], t["contracts"], t["entry"], rates[h]) for h in hours) + 0.0


# Journal ---------------------------------------------------------------------------------------------
def _same(e: Mapping[str, Any], t: Mapping[str, Any]) -> bool:
    """Did the owner already write this trade down by hand?"""
    return (e["kind"] == "taken" and not d.is_spot(e) and e["money"] == "real" and not e.get("coinbase") and (e["coin"], e["direction"]) == (t["coin"], t["direction"])
            and int(e["contracts"]) == t["contracts"] and abs(e["opened"] - t["opened"]) <= DAY and abs(e["entry"] / t["entry"] - 1) <= 0.01)


def _flags(desk: Desk, t: Mapping[str, Any], signal: Optional[str], others: List[Dict[str, Any]], eurusd: float) -> List[str]:
    """Broken rules that the trades themselves show. Without a stop, the risk of the trade is unknown."""
    flags = [] if signal else ["NO_SIGNAL"]
    held = desk.get("set.equity_eur")
    if held:
        mine = [e for e in others if e["kind"] == "taken" and e["money"] == "real"]
        size = sum(CONTRACTS[x["coin"]].notional(x["entry"], int(x["contracts"])) for x in [e for e in mine if not e["closed"] and not d.is_spot(e)] + [t])
        if size > desk.settings(t["opened"])["max_leverage"] * held * eurusd * 1.05:
            flags.append("OVER_LEVERAGE")
        counted = [e for e in mine if e["closed"] and e["closed"] <= t["opened"] and not e.get("before")]
        start = held - sum(d.result_eur(e) or 0.0 for e in counted)
        if counted and d.loss_guard(counted, start, desk.limits(t["opened"]), t["opened"], "real", desk.get("reviewed.real"))[0]:
            flags.append("DURING_COOLDOWN")
    if t["averaged"]:
        flags.append("AVERAGED_DOWN")
    return flags


def _signal(desk: Desk, t: Mapping[str, Any]) -> Optional[str]:
    """A signal of this app that was open when the trade began."""
    for r in desk.db.execute("SELECT key, signal FROM signals WHERE ts<=? AND ts>? ORDER BY ts DESC", (t["opened"], t["opened"] - DAY)):
        s = json.loads(r["signal"])
        if (s.get("coin"), s.get("direction")) == (t["coin"], t["direction"]) and t["opened"] < s.get("expires", 0):
            return r["key"]
    return None


def write_down(desk: Desk, found: List[Dict[str, Any]], connected: int, eurusd: float, rates: Callable[[str], Mapping[int, float]]) -> int:
    """Put these trades in the journal, once each. What the owner wrote stays. Returns how many entries are new or changed."""
    hidden, changed = set(desk.get("account.hidden", [])), 0
    for t in found:
        if t["key"] in hidden:
            continue
        entries = desk.entries()
        e = next((x for x in entries if x.get("coinbase") == t["key"]), None) or next((x for x in entries if _same(x, t)), None)
        old = dict(e) if e else None
        if e is None:
            signal = _signal(desk, t)
            before = t["opened"] < connected
            e = {"kind": "taken", "money": "real", "signal": signal, "coin": t["coin"], "direction": t["direction"], "stop": None, "emotion": None, "note": None,
                 "broke": None, "created": t["opened"], "fees": None, "funding": None, "exit": None, "closed": None,
                 "before": before, "flags": (["AVERAGED_DOWN"] if t["averaged"] else []) if before else _flags(desk, t, signal, entries, eurusd)}
        if t["averaged"] and "AVERAGED_DOWN" not in e["flags"]:
            e["flags"] = e["flags"] + ["AVERAGED_DOWN"]
        e.update(coinbase=t["key"], opened=t["opened"], contracts=t["contracts"], entry=t["entry"])
        if t["closed"]:
            if e["closed"] != t["closed"]:
                paid = funding_paid(rates(t["coin"]), t)
                if e.get("funding") is None or not e["closed"]:
                    e.update(funding=paid or 0.0, funding_source="none" if paid is None else "recorded")
                e["eurusd"] = eurusd
            e.update(exit=t["exit"], fees=t["fees"], closed=t["closed"])
        elif not e.get("eurusd"):
            e["eurusd"] = eurusd
        if e != old:
            desk.write(e)
            changed += 1
    return changed


# What the app calls ----------------------------------------------------------------------------------
def equity_eur(cash: Optional[List[Any]], futures: Optional[Mapping[str, Any]], eurusd: Optional[float]) -> Optional[float]:
    """Money in both accounts plus the result of open futures. Coins are not counted: their value moves and is not free to use."""
    if cash is None or not eurusd:
        return None
    in_eur = lambda currency, x: x if CASH.get(currency, currency) == "EUR" else x / eurusd
    return sum(in_eur(c, x) for c, x in cash) + (in_eur(futures["currency"], futures["cash"] + futures["open_result"]) if futures else 0.0)


def size_eur(equity: Optional[float], spot: Optional[Mapping[str, Any]]) -> Optional[float]:
    """The account size that the app may suggest. None if much of the money is in coins: cash alone would then be far too low."""
    if equity is None or spot is None or not spot["whole"] or equity <= 0:
        return None
    return equity if sum(c["value"] for c in spot["coins"]) <= 0.05 * equity else None


def spot_eur(known: Mapping[str, Any], eurusd: Optional[float]) -> Optional[Dict[str, Any]]:
    """What is in the spot account, in euros. A coin without a price has no value here, and then the total says that it is not whole."""
    if known.get("cash") is None or known.get("coins") is None:
        return None
    in_eur = lambda currency, x: x if CASH.get(currency) == "EUR" else x / eurusd if eurusd else None
    rows = [dict(c, value=None if c["price"] is None else in_eur(c["currency"], c["amount"] * c["price"])) for c in known["coins"]]
    values = [in_eur(c, x) for c, x in known["cash"]] + [r["value"] for r in rows]
    return {"coins": sorted(rows, key=lambda r: (r["value"] is None, -(r["value"] or 0.0), r["coin"])), "total": sum(v for v in values if v is not None),
            "whole": None not in values}


def update(recording: Store, desk: Desk, token: Token, now: int, transport: Send = send) -> str:
    """Read the account once. Returns "" or a code. After KEY_CAN_TRADE the caller must delete the key."""
    reader, known = Reader(token, transport), desk.get("account") or {"connected": now}
    known["tried"] = now
    desk.put("account", known)
    try:
        reader.check_rights()
    except Trouble as e:
        known["problem"] = str(e)
        desk.put("account", known)
        return str(e)
    out: Dict[str, Any] = {"connected": known["connected"], "tried": now, "ts": now, "problem": None, "missing": {}, "cut": known.get("cut", []),
                           "unused": known.get("unused", 0), "older_hidden": known.get("older_hidden", False)}

    def part(name: str, work: Callable[[], Any]) -> Any:
        """One refused part must not hide the others. Without a connection there is no point in going on."""
        try:
            return work()
        except Trouble as e:
            if str(e) in ("ACCOUNT_NO_CONNECTION", "ACCOUNT_BUSY", "ACCOUNT_KEY_REFUSED"):
                raise
            out["missing"][name] = str(e)
            return None

    try:
        out["cash"], held = part("cash", reader.spot_account) or (None, None)
        found = (part("prices", lambda: reader.prices([c for c, _ in held])) or {}) if held else {}
        out["coins"] = None if held is None else [{"coin": c, "amount": x, "price": found.get(c, (None, None))[0], "currency": found.get(c, (None, None))[1]} for c, x in held]
        out["futures"] = part("futures", reader.futures)
        out["spot"] = spot = known.get("spot") or {"ts": 0}
        if now - spot["ts"] >= DAY or "spot" in known.get("missing", {}):
            fee, products = part("spot", reader.spot_fee), part("spot", reader.spot_products)
            out["spot"] = {"ts": now, "fee": spot.get("fee") if fee is None else fee, "products": spot.get("products") if products is None else products}
        before = part("positions", reader.positions)
        last = desk.db.execute("SELECT max(ts) FROM fills").fetchone()[0]
        got = part("trades", lambda: reader.fills(max(last - DAY, now - FIRST_LOOK) if last else now - FIRST_LOOK, now))
        out["positions"] = after = part("positions", reader.positions)
    except Trouble as e:
        known["problem"] = str(e)
        desk.put("account", known)
        return str(e)
    if got:
        fills, odd, hidden = got
        with desk.db:
            desk.db.executemany("INSERT OR REPLACE INTO fills VALUES(?,?,?)", [(f.id, f.ts, json.dumps(f)) for f in fills])
        out["unused"], out["older_hidden"] = max(odd, out["unused"]), hidden or out["older_hidden"]
    fx = desk.get("eurusd")
    if got and fx and _held(before) == _held(after):      # nothing was traded while we were reading
        kept = [Fill(*json.loads(r[0])) for r in desk.db.execute("SELECT fill FROM fills")]
        whole_trades, out["cut"] = trades(kept, _held(after))
        write_down(desk, whole_trades, known["connected"], fx["rate"], lambda coin: recording.funding(CONTRACTS[coin].product_id))
    desk.put("account", out)
    return ""


def _held(positions: Optional[List[Dict[str, Any]]]) -> Optional[Dict[str, int]]:
    return None if positions is None else {p["product"]: p["direction"] * int(p["contracts"]) for p in positions}


def due(desk: Desk, now: int) -> bool:
    return now - (desk.get("account") or {}).get("tried", 0) >= EVERY


def forget(desk: Desk) -> None:
    """Disconnect. Trades already in the journal stay there, because they are the owner's."""
    with desk.db:
        desk.db.execute("DELETE FROM fills")
        desk.db.execute("DELETE FROM kv WHERE key='account'")


def connect(recording_path: str, desk_path: str, key: Any) -> str:
    """First use of a key: only if Coinbase says that it can do nothing but look. Returns "" or a code."""
    try:
        Reader(key.token).check_rights()
    except Trouble as e:
        return str(e)
    recording, desk = Store(recording_path), Desk(desk_path)
    try:
        forget(desk)
        code = update(recording, desk, key.token, int(time.time()))
        if code.startswith("KEY_"):
            forget(desk)
            return code
        return ""                # the key is good; what could not be read is shown on the account screen
    finally:
        recording.close()
        desk.close()


def refresh(recording_path: str, desk_path: str, key: Any) -> str:
    recording, desk = Store(recording_path), Desk(desk_path)
    try:
        return update(recording, desk, key.token, int(time.time()))
    finally:
        recording.close()
        desk.close()


def disconnect(desk_path: str) -> None:
    desk = Desk(desk_path)
    try:
        forget(desk)
    finally:
        desk.close()
