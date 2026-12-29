"""What the app remembers about its owner: settings, journal, signals and alerts. It never leaves the phone.

It lives in a database of its own, so that nothing here can touch the recording.
"""
from __future__ import annotations

import json
import re
from typing import Any, Dict, List, NamedTuple, Optional, Sequence, Tuple

from .bars import DAY
from .contracts import CONTRACTS
from .margin import MarginModel
from .risk import LossGuard, OpenRisk, RiskLimits
from .spikes import DEFAULT_EXIT, EXITS, RISES, first_stop
from .store import Store

_SCHEMA = """
CREATE TABLE IF NOT EXISTS kv(key TEXT PRIMARY KEY, value TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY, entry TEXT);
CREATE TABLE IF NOT EXISTS signals(key TEXT PRIMARY KEY, ts INTEGER, signal TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS alerts(key TEXT PRIMARY KEY, ts INTEGER, title TEXT, body TEXT, mailed INTEGER) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS fills(id TEXT PRIMARY KEY, ts INTEGER, fill TEXT) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS spikes(id INTEGER PRIMARY KEY, ts INTEGER, coin TEXT, spike TEXT);
CREATE TABLE IF NOT EXISTS bursts(id INTEGER PRIMARY KEY, ts INTEGER, coin TEXT, spike TEXT);
CREATE TABLE IF NOT EXISTS urges(id INTEGER PRIMARY KEY, ts INTEGER, coin TEXT, urge TEXT);
"""

LOOSEN_DELAY = DAY
VOLUME_TIMES = (20, 50, 100)     # times the usual volume, from which the owner may be told
_R = RiskLimits()
# Numbers where more means more risk, with their defaults. The caps are enforced by RiskLimits as well.
RISK_DEFAULTS: Dict[str, Optional[float]] = {
    "equity_eur": None, "risk_per_trade": _R.risk_per_trade, "max_leverage": _R.max_leverage,
    "daily_loss": _R.daily_loss, "weekly_loss": _R.weekly_loss, "max_drawdown": _R.max_drawdown,
    "spot_budget_usd": None,                 # the most that may be in spot coins at once, as it was typed before the app counted in euros
    "spot_budget_eur": None}                 # and as it is typed now. The newer one counts, and settings() gives both.
BUDGETS = ("spot_budget_usd", "spot_budget_eur")
CAPS = {k: RiskLimits._CAPS[k] for k in RISK_DEFAULTS if k in RiskLimits._CAPS}
PLAIN_DEFAULTS: Dict[str, Any] = {
    "coins": ["BTC", "ETH"],                 # shown first and used for alerts
    "strategies_off": [],
    "quiet": {"on": False, "from": "22:00", "to": "07:00"},
    "alert_signals": True, "alert_warnings": True,
    "spikes": False, "spike_wifi": False, "spike_rise": RISES[0], "spike_exit": DEFAULT_EXIT,
    "volume_alerts": False, "volume_times": 50,
    "language": "auto", "theme": "dark", "motion": True, "demo": False, "welcomed": False,
}
FLAGS = ("NO_SIGNAL", "OVER_RISK", "OVER_LEVERAGE", "AVERAGED_DOWN", "WIDENED_STOP", "DURING_COOLDOWN", "OVER_BUDGET")


class Refused(ValueError):
    """The request breaks a rule. The message is a code that the screens translate."""


def follows_live(settings: Dict[str, Any]) -> bool:
    """Does the owner want live prices? Spikes and unusual volume share one connection."""
    return settings["spikes"] or settings["volume_alerts"]


def _seen(table: str) -> str:
    if table not in ("spikes", "bursts"):
        raise ValueError(table)
    return table


class Desk(Store):
    def __init__(self, path: str):
        super().__init__(path)
        self.db.executescript(_SCHEMA)

    def get(self, key: str, default: Any = None) -> Any:
        r = self.db.execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else default

    def put(self, key: str, value: Any) -> None:
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES(?,?)", (key, json.dumps(value)))

    # settings: tightening a limit is instant, loosening one waits a day ---------------------------
    def settings(self, now: int) -> Dict[str, Any]:
        out = {k: self.get("set." + k, d) for k, d in PLAIN_DEFAULTS.items()}
        out["pending"] = {}
        for k, d in RISK_DEFAULTS.items():
            out[k] = self.get("set." + k, d)
            wait = self.get("wait." + k)
            if wait and wait["at"] <= now:
                self._apply(k, wait["value"])
                out[k] = wait["value"]
            elif wait:
                out["pending"][k] = wait
        wait = self.get("wait.strategies_off")
        if wait and wait["at"] <= now:
            self._apply("strategies_off", wait["value"])
            out["strategies_off"] = wait["value"]
        elif wait:
            out["pending"]["strategies_off"] = wait
        fx = self.get("eurusd")
        if out["spot_budget_eur"] is not None:
            out["spot_budget_usd"] = out["spot_budget_eur"] * fx["rate"] if fx else None
        elif fx and out["spot_budget_usd"] is not None:
            out["spot_budget_eur"] = out["spot_budget_usd"] / fx["rate"]
        return out

    def _apply(self, key: str, value: Any) -> None:
        self.put("set." + key, value)
        with self.db:
            self.db.execute("DELETE FROM kv WHERE key=?", ("wait." + key,))
            if key in BUDGETS:               # one budget, whichever currency it was typed in
                other = BUDGETS[1 - BUDGETS.index(key)]
                self.db.execute("DELETE FROM kv WHERE key IN (?,?)", ("set." + other, "wait." + other))

    def change(self, key: str, value: Any, now: int) -> None:
        current = self.settings(now)
        if key in RISK_DEFAULTS:
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not 0 < value < 1e9:
                raise Refused("NOT_A_NUMBER")
            if key in CAPS and value > CAPS[key] + 1e-12:
                raise Refused("ABOVE_HARD_CAP")
            if key == "spot_budget_eur" and current[key] is None and current["spot_budget_usd"] is not None:
                raise Refused("NO_EXCHANGE_RATE")            # unknown whether the new budget is larger
            looser = current[key] is not None and value > current[key]
        elif key == "strategies_off":
            value = sorted(set(value))
            looser = bool(set(current[key]) - set(value))
            if looser and set(value) - set(current[key]):  # one goes off now, while another still waits to come on
                self.put("set." + key, sorted(set(value) | set(current[key])))
        elif key in PLAIN_DEFAULTS:
            if type(value) is not type(PLAIN_DEFAULTS[key]):
                raise Refused("NOT_A_SETTING")
            if key == "coins" and not (value and set(value) <= set(CONTRACTS)) or key == "spike_rise" and value not in RISES or key == "spike_exit" and value not in EXITS or key == "volume_times" and value not in VOLUME_TIMES:
                raise Refused("NOT_A_SETTING")
            looser = False
        else:
            raise Refused("NOT_A_SETTING")
        if looser:
            self.put("wait." + key, {"value": value, "at": now + LOOSEN_DELAY})
        else:
            self._apply(key, value)

    def limits(self, now: int) -> RiskLimits:
        s = self.settings(now)
        return RiskLimits(**{k: s[k] for k in CAPS})

    # journal --------------------------------------------------------------------------------------
    def entries(self) -> List[Dict[str, Any]]:
        return [dict(json.loads(r["entry"]), id=r["id"]) for r in self.db.execute("SELECT * FROM journal ORDER BY id")]

    def entry(self, id: int) -> Dict[str, Any]:
        r = self.db.execute("SELECT entry FROM journal WHERE id=?", (id,)).fetchone()
        if r is None:
            raise Refused("NO_SUCH_ENTRY")
        return dict(json.loads(r[0]), id=id)

    def write(self, entry: Dict[str, Any]) -> int:
        body = json.dumps({k: v for k, v in entry.items() if k != "id"})
        with self.db:
            if entry.get("id"):
                self.db.execute("UPDATE journal SET entry=? WHERE id=?", (body, entry["id"]))
                return entry["id"]
            return self.db.execute("INSERT INTO journal(entry) VALUES(?)", (body,)).lastrowid

    def remove(self, id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM journal WHERE id=?", (id,))

    # signals and alerts ---------------------------------------------------------------------------
    def remember_signal(self, key: str, ts: int, signal: Dict[str, Any]) -> bool:
        """Keep a signal as it was first shown. Returns False if it was already there."""
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO signals VALUES(?,?,?)", (key, ts, json.dumps(signal))).rowcount > 0

    def signal(self, key: str) -> Optional[Dict[str, Any]]:
        r = self.db.execute("SELECT signal FROM signals WHERE key=?", (key,)).fetchone()
        return json.loads(r[0]) if r else None

    def past_signals(self, count: int) -> List[Dict[str, Any]]:
        """The newest signals as they were first shown."""
        return [json.loads(r["signal"]) for r in self.db.execute("SELECT signal FROM signals ORDER BY ts DESC, key LIMIT ?", (count,))]

    def raise_alert(self, key: str, ts: int, title: str, body: str, email: bool = True) -> bool:
        """The key makes an alert unique, so opening the app or a restart can't repeat it."""
        with self.db:
            return self.db.execute("INSERT OR IGNORE INTO alerts VALUES(?,?,?,?,?)", (key, ts, title, body, int(not email))).rowcount > 0

    def unmailed(self, since: int) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT * FROM alerts WHERE mailed=0 AND ts>=? ORDER BY ts, key", (since,))]

    def mark_mailed(self, key: str) -> None:
        with self.db:
            self.db.execute("UPDATE alerts SET mailed=1 WHERE key=?", (key,))

    def recent_alerts(self, count: int = 30) -> List[Dict[str, Any]]:
        return [dict(r) for r in self.db.execute("SELECT key, ts, title, body FROM alerts ORDER BY ts DESC, key LIMIT ?", (count,))]

    # spikes, and bursts of trading: two tables of the same shape, kept for the scorecard ------------
    def save_spike(self, coin: str, ts: int, spike: Dict[str, Any], table: str = "spikes") -> int:
        with self.db:
            self.db.execute("DELETE FROM %s WHERE ts<?" % _seen(table), (ts - 400 * DAY,))
            return self.db.execute("INSERT INTO %s(ts, coin, spike) VALUES(?,?,?)" % _seen(table), (ts, coin, json.dumps(spike))).lastrowid

    def score_spike(self, id: int, score: Dict[str, Any], table: str = "spikes") -> None:
        """What the coin did afterwards, see score.py. The alert itself stays as it was."""
        with self.db:
            spike = json.loads(self.db.execute("SELECT spike FROM %s WHERE id=?" % _seen(table), (id,)).fetchone()[0])
            self.db.execute("UPDATE %s SET spike=? WHERE id=?" % _seen(table), (json.dumps(dict(spike, score=score)), id))

    def spikes(self, since: int = 0, count: int = 50, table: str = "spikes") -> List[Dict[str, Any]]:
        return [dict(json.loads(r["spike"]), id=r["id"], ts=r["ts"], coin=r["coin"])
                for r in self.db.execute("SELECT * FROM %s WHERE ts>=? ORDER BY ts DESC, id DESC LIMIT ?" % _seen(table), (since, count))]

    # urges: the coins the owner was tempted to buy, see urges.py ------------------------------------
    def save_urge(self, id: Optional[int], coin: str, ts: int, urge: Dict[str, Any]) -> int:
        with self.db:
            return self.db.execute("INSERT OR REPLACE INTO urges(id, ts, coin, urge) VALUES(?,?,?,?)", (id, ts, coin, json.dumps(urge))).lastrowid

    def urges(self) -> List[Dict[str, Any]]:
        """The newest first."""
        return [dict(json.loads(r["urge"]), id=r["id"], ts=r["ts"], coin=r["coin"]) for r in self.db.execute("SELECT * FROM urges ORDER BY ts DESC, id DESC")]

    def delete_urge(self, id: int) -> None:
        with self.db:
            self.db.execute("DELETE FROM urges WHERE id=?", (id,))

    # backup ---------------------------------------------------------------------------------------
    def dump(self) -> Dict[str, Any]:
        """Settings, journal and urges. Market data, the keys and what Coinbase says about the account stay out."""
        kv = {r["key"]: json.loads(r["value"]) for r in self.db.execute("SELECT * FROM kv WHERE key LIKE 'set.%' OR key LIKE 'wait.%'")}
        return {"schema": 1, "kv": kv, "journal": self.entries(), "stops": self.get("stops", {}), "urges": self.urges()}

    def load_dump(self, d: Dict[str, Any], now: int) -> None:
        """Replace settings and journal. Risk limits looser than today's still wait a day."""
        if not isinstance(d, dict) or d.get("schema") != 1:
            raise Refused("BACKUP_TOO_NEW" if isinstance(d, dict) and (d.get("schema") or 0) > 1 else "NOT_A_BACKUP")
        kv, journal = d["kv"], d["journal"]
        for e in journal:
            _check_entry(e)
        from .urges import check
        urges = d.get("urges")               # older backups have none, and then the ones on this phone stay
        for u in urges or ():
            check(u)
        stops = d.get("stops")               # nor these
        try:
            for coin, s in (stops or {}).items():
                for k in ("price", "set", "seen"):
                    _number(s, k)
                if s.get("wait"):
                    _number(s["wait"], "at")
                    s["wait"]["price"] is None or _number(s["wait"], "price")
        except Refused as e:
            raise Refused("NOT_A_BACKUP") from e
        changes = [(k[4:], v) for k, v in kv.items() if k.startswith("set.") and k[4:] in (*RISK_DEFAULTS, *PLAIN_DEFAULTS)]
        with self.db:
            self.db.execute("DELETE FROM journal")
            self.db.executemany("INSERT INTO journal(id, entry) VALUES(?,?)",
                                [(e["id"], json.dumps({k: v for k, v in e.items() if k != "id"})) for e in journal])
            if urges is not None:
                self.db.execute("DELETE FROM urges")
                self.db.executemany("INSERT INTO urges(id, ts, coin, urge) VALUES(?,?,?,?)",
                                    [(u["id"], u["ts"], u["coin"], json.dumps({k: v for k, v in u.items() if k not in ("id", "ts", "coin")})) for u in urges])
        if stops is not None:
            self.put("stops", stops)
        for k, v in changes:
            if v is not None:
                self.change(k, v, now)

    def forget_everything(self) -> None:
        with self.db:
            for t in ("kv", "journal", "signals", "alerts", "fills", "spikes", "bursts", "urges"):
                self.db.execute("DELETE FROM " + t)


def note_entry(desk: Desk, id: int, emotion: Optional[str], note: Optional[str], broke: Optional[str]) -> None:
    """What only the owner knows about a trade. It can be added later, for example to a trade read from Coinbase."""
    e = desk.entry(id)
    for k, v in (("emotion", emotion), ("note", note), ("broke", broke)):
        if v is not None and (not isinstance(v, str) or len(v) > 500):
            raise Refused("BAD_NOTE")
        e[k] = v or None
    desk.write(e)


# Trades the owner writes down -----------------------------------------------------------------------
def _number(e: Dict[str, Any], key: str, positive: bool = True) -> float:
    v = e.get(key)
    if not isinstance(v, (int, float)) or isinstance(v, bool) or abs(v) > 1e12 or v != v or (positive and v <= 0):
        raise Refused("BAD_" + key.upper())
    return v


def _check_entry(e: Dict[str, Any]) -> None:
    if is_spot(e):
        return _check_spot(e)
    if e.get("kind") not in ("taken", "skipped") or e.get("coin") not in CONTRACTS or e.get("direction") not in (1, -1):
        raise Refused("BAD_ENTRY")
    if e["kind"] == "taken":
        if e.get("money") not in ("paper", "real"):
            raise Refused("BAD_MONEY")
        contracts = _number(e, "contracts")
        if contracts != int(contracts):
            raise Refused("BAD_CONTRACTS")
        entry = _number(e, "entry")
        if e.get("coinbase") and e.get("stop") is None:
            return                           # Coinbase's list of trades holds no stop
        stop = _number(e, "stop")
        if e.get("closed") is None and (entry - (e.get("first_stop") or stop)) * e["direction"] <= 0:
            raise Refused("BAD_STOP")


def is_spot(e: Dict[str, Any]) -> bool:
    return e.get("market") == "spot"


def _check_spot(e: Dict[str, Any]) -> None:
    """A coin that was bought. `contracts` holds the number of coins, which need not be whole."""
    if e.get("kind") != "taken" or e.get("direction") != 1 or not re.fullmatch(r"[A-Z0-9]{1,20}", str(e.get("coin"))) or e.get("exit_rule") not in EXITS:
        raise Refused("BAD_ENTRY")
    if e.get("money") not in ("paper", "real"):
        raise Refused("BAD_MONEY")
    _number(e, "contracts")
    _number(e, "stop")
    if e.get("closed") is None and not _number(e, "first_stop") < _number(e, "entry"):
        raise Refused("BAD_STOP")


def buy_spot(desk: Desk, coin: str, price: float, usd: float, money: str, exit_rule: str, spike: Optional[int], now: int, eurusd: Optional[float],
             budget: Optional[float], most: Optional[float], blocked: Optional[str]) -> int:
    """Write down a coin that the owner says they bought. `budget` is for all spot coins, `most` is what the limits allow now, both in dollars.

    No tested signal stands behind a spike, and the journal says so.
    """
    _number({"entry": price}, "entry")
    _number({"amount": usd}, "amount")
    if exit_rule not in EXITS:
        raise Refused("BAD_ENTRY")
    stop = first_stop(price, EXITS[exit_rule])
    e = {"kind": "taken", "market": "spot", "money": money, "signal": None, "coin": coin, "direction": 1, "contracts": usd / price, "entry": price, "stop": stop,
         "first_stop": stop, "exit_rule": exit_rule, "spike": spike, "emotion": None, "note": None, "broke": None, "created": now, "opened": now, "closed": None,
         "exit": None, "fees": None, "funding": None, "eurusd": eurusd}
    _check_spot(e)
    others = [o for o in open_trades(desk) if o["money"] == money and is_spot(o)]
    e["flags"] = [f for f, on in (("NO_SIGNAL", True), ("OVER_RISK", most is not None and usd > most * 1.05),
                                  ("OVER_BUDGET", budget is not None and sum(cost_of(o) for o in others) + usd > budget * 1.001),
                                  ("AVERAGED_DOWN", any(o["coin"] == coin and price < o["entry"] for o in others)), ("DURING_COOLDOWN", bool(blocked))) if on]
    return desk.write(e)


def add_entry(desk: Desk, e: Dict[str, Any], now: int, eurusd: Optional[float], equity: Optional[float],
              blocked: Optional[str]) -> int:
    """`equity` is the account in dollars, `blocked` the loss limit in force, if any.

    Rules that were broken are written down, not hidden.
    """
    e = {k: e.get(k) for k in ("kind", "money", "signal", "coin", "direction", "contracts", "entry", "stop", "emotion", "note", "broke")}
    _check_entry(e)
    e["created"] = now
    if e["kind"] == "skipped":
        return desk.write(e)
    e.update(opened=now, first_stop=e["stop"], closed=None, exit=None, fees=None, funding=None, eurusd=eurusd)
    flags, s = [], desk.settings(now)
    others = [o for o in open_trades(desk) if o["money"] == e["money"] and not is_spot(o)]
    if not e["signal"]:
        flags.append("NO_SIGNAL")
    if equity:
        if risk_of(e) > s["risk_per_trade"] * equity * 1.05:
            flags.append("OVER_RISK")
        if sum(cost_of(o) for o in others + [e]) > s["max_leverage"] * equity * 1.05:
            flags.append("OVER_LEVERAGE")
    if any(o["coin"] == e["coin"] and o["direction"] == e["direction"] and (e["entry"] - o["entry"]) * e["direction"] < 0 for o in others):
        flags.append("AVERAGED_DOWN")
    if blocked:
        flags.append("DURING_COOLDOWN")
    e["flags"] = flags
    return desk.write(e)


def move_stop(desk: Desk, id: int, stop: float, equity: Optional[float] = None) -> None:
    """The first stop of a trade that came from Coinbase is judged like the stop of any new trade. `equity` is in dollars."""
    e = desk.entry(id)
    if e["kind"] != "taken" or e["closed"]:
        raise Refused("ALREADY_CLOSED")
    _number({"stop": stop}, "stop")
    if e["stop"] is None:
        if (e["entry"] - stop) * e["direction"] <= 0:
            raise Refused("BAD_STOP")
        e["first_stop"] = e["stop"] = stop
        if equity and risk_of(e) > desk.get("set.risk_per_trade", RISK_DEFAULTS["risk_per_trade"]) * equity * 1.05:
            e["flags"].append("OVER_RISK")
    if (stop - e["stop"]) * e["direction"] < 0 and "WIDENED_STOP" not in e["flags"]:
        e["flags"].append("WIDENED_STOP")
    e["stop"] = stop
    desk.write(e)


def close_entry(desk: Desk, id: int, exit: float, fees: float, funding: float, now: int, eurusd: Optional[float],
                emotion: Optional[str] = None, broke: Optional[str] = None) -> None:
    """Fees and funding in dollars. Funding is what was paid, so receiving it is negative."""
    e = desk.entry(id)
    if e["kind"] != "taken" or e["closed"]:
        raise Refused("ALREADY_CLOSED")
    rate = eurusd or e["eurusd"]
    if not rate:
        raise Refused("NO_EXCHANGE_RATE")
    e.update(exit=_number({"exit": exit}, "exit"), fees=_number({"fees": fees}, "fees", False),
             funding=_number({"funding": funding}, "funding", False), closed=now, eurusd=rate)
    e["emotion"], e["broke"] = emotion or e.get("emotion"), broke or e.get("broke")
    desk.write(e)
    held = desk.settings(now)["equity_eur"]
    if e["money"] == "real" and held:  # so that the next position is sized from what is left
        desk.put("set.equity_eur", max(0.01, held + result_eur(e)))


def cost_of(e: Dict[str, Any]) -> float:
    return e["contracts"] * e["entry"] if is_spot(e) else CONTRACTS[e["coin"]].notional(e["entry"], int(e["contracts"]))


def _gain(e: Dict[str, Any], price: float) -> float:
    """Dollars won if the trade ends at this price, before costs."""
    return e["contracts"] * (price - e["entry"]) if is_spot(e) else CONTRACTS[e["coin"]].pnl(e["direction"], int(e["contracts"]), e["entry"], price)


def risk_of(e: Dict[str, Any]) -> float:
    """Dollars lost if the stop is hit, before fees. Without a stop, everything the position is worth is at risk."""
    if e["stop"] is None:
        return cost_of(e)
    return max(0.0, -_gain(e, e["stop"]))


def result_eur(e: Dict[str, Any]) -> Optional[float]:
    if e["kind"] != "taken" or not e["closed"]:
        return None
    return (_gain(e, e["exit"]) - e["fees"] - e["funding"]) / e["eurusd"]


def open_trades(desk_or_entries: Any) -> List[Dict[str, Any]]:
    entries = desk_or_entries.entries() if isinstance(desk_or_entries, Desk) else desk_or_entries
    return [e for e in entries if e["kind"] == "taken" and not e["closed"]]


def open_risks(entries: Sequence[Dict[str, Any]], margins: Dict[str, MarginModel], money: str) -> List[OpenRisk]:
    out = []
    for e in open_trades(entries):
        if e["money"] == money and is_spot(e):       # the same bet as a long future, but nothing is borrowed and nothing can be liquidated
            out.append(OpenRisk(e["coin"], 1, risk_of(e), 0.0, 0.0))
        elif e["money"] == money:
            notional = cost_of(e)
            out.append(OpenRisk(e["coin"], e["direction"], risk_of(e), notional,
                                margins[e["coin"]].rate(e["direction"]) * notional))
    return out


def loss_guard(entries: Sequence[Dict[str, Any]], start_eur: float, limits: RiskLimits, now: int, money: str,
               reviewed: Optional[int] = None) -> Tuple[Optional[str], int]:
    """The loss limit in force on the owner's own trades, and when it ends (0 if it needs a review).

    `start_eur` is the account before the first of these trades. After a review, at `reviewed`, earlier
    trades stop counting a day later. Trades from before the account was connected never count: money may have come and gone since.
    """
    done = sorted((e for e in entries if e.get("closed") and e["money"] == money and not e.get("before")), key=lambda e: e["closed"])
    if reviewed is not None and now < reviewed + LOOSEN_DELAY:
        return "REVIEWED", reviewed + LOOSEN_DELAY
    equity, guard = start_eur, None
    for e in done:
        if guard is None and (reviewed is None or e["closed"] > reviewed):
            guard = LossGuard(limits, equity, e["opened"])
        equity += result_eur(e)
        if equity <= 0:
            return "DRAWDOWN_HALT", 0
        if guard:
            guard.update(e["closed"], equity)
    if guard is None:
        return None, 0
    reason = guard.blocked(now)
    return reason, 0 if guard.halted else guard.until
