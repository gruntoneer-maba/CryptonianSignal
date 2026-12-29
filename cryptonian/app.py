"""What the screens call. Every view is a plain function of a Scene, so real and made-up data look the same.

`call` takes and returns JSON text. Sums of money are in euros where the key ends in _eur, otherwise in dollars.
"""
from __future__ import annotations

import hashlib
import json
import math
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import account as own
from . import bursts as volume
from . import buycheck
from . import desk as d
from . import ideas as thoughts
from . import score
from . import spot
from . import stops as own_stops
from . import urges as tempted
from .backtest import Signal
from .bars import DAY, HOUR, Bar, resample
from .contracts import CONTRACTS
from .desk import Desk, Refused
from .health import blocking, check_series
from .indicators import atr
from .live import Live, entry_zone, history, plan, typical_hold
from .metrics import daily_returns, drawdown, sharpe
from .regime import MEMORY, latest
from .risk import assumed_gap, loss_per_contract
from .scene import DEMO_EURUSD, PAPER_USD, REAL, STALE, Scene, made_up, real
from .sessions import in_weekly_closure
from .store import Store
from .spikes import EXITS, RISES, RULES, after_costs, break_even, first_stop
from .strategies import GRIDS
from .universe import QUOTE_DAYS

FRAME = 4 * HOUR
FALL = 0.10                       # coins tend to fall together, so this is asked of futures and spot at once
PAPER_NEEDS = {"days": 56, "signals": 30}
IDEAS = ("A-trend", "B-breakout", "C-pullback", "D-crowded", "E-basis", "F-squeeze")


NO_MARKET = ("settings", "change", "backup", "backup_file", "restore", "forget", "own_account", "journal_note", "spot_market", "scorecard", "bursts", "urges", "urge", "urge_feel", "urge_delete", "search", "stops", "stop_set", "ideas", "spikes", "practise")  # these must answer at once
SPOT_TRADE = ("spot_plan", "spot_buy", "buy_check")   # and these soon


def get_scene(recording: Store, desk: Desk, clock: Optional[float] = None, view: str = "") -> Scene:
    clock = time.time() if clock is None else clock
    demo = desk.get("set.demo", False)
    if view in NO_MARKET or view in SPOT_TRADE and not demo:
        fx = desk.get("eurusd") if view in SPOT_TRADE else None
        return Scene(REAL, int(clock) // HOUR * HOUR, int(clock), fx["rate"] if fx else None, {}, {}, {})
    return made_up(int(clock // DAY)) if demo else real(recording, desk, clock)


# Shared pieces -------------------------------------------------------------------------------------
def _bars(s: Scene, coin: str, days: int = 60) -> List[Bar]:
    return resample([b for b in s.candles.get(coin) or () if b.start >= s.now - days * DAY], FRAME, s.now)


def regime(s: Scene, coin: str) -> str:
    bars = _bars(s, coin)
    if len(bars) < MEMORY or bars[-1].start + 2 * FRAME < s.now:
        return "unknown"
    return latest(bars)


def entries(s: Scene, desk: Desk) -> List[Dict[str, Any]]:
    return desk.entries() if s.journal is None else s.journal


def account(s: Scene, desk: Desk, money: str) -> Optional[float]:
    """Dollars in the owner's account: the paper account, or the real one as they entered it."""
    if money == "paper":
        return PAPER_USD
    held = desk.settings(s.clock)["equity_eur"]
    return held * s.eurusd if held and s.eurusd else None


def guard(s: Scene, desk: Desk, money: str) -> Tuple[Optional[str], int]:
    mine, now = entries(s, desk), account(s, desk, money)
    if now is None or not s.eurusd:
        return None, 0
    done = sum(d.result_eur(e) for e in mine if e.get("closed") and e["money"] == money and not e.get("before"))
    start = now / s.eurusd - (done if money == "real" else 0.0)
    return d.loss_guard(mine, start, desk.limits(s.clock), s.clock, money, desk.get("reviewed." + money) if s.journal is None else None)


def exposure(s: Scene, desk: Desk, money: str) -> Dict[str, Any]:
    equity, held = account(s, desk, money), d.open_risks(entries(s, desk), _margins(s), money)
    limits = desk.limits(s.clock)
    risk, notional = sum(o.risk for o in held), sum(o.notional for o in held)
    mine = [e for e in d.open_trades(entries(s, desk)) if e["money"] == money]
    coins, future = [e for e in mine if d.is_spot(e)], [e for e in mine if not d.is_spot(e)]
    in_spot = sum(d.cost_of(e) for e in coins) / s.eurusd if s.eurusd else None
    known = own.spot_eur(desk.get("account") or {}, s.eurusd) if money == "real" and s.label == REAL else None
    if known and in_spot is not None:            # what Coinbase reports holds the coins from the journal too, so the larger figure is the whole
        in_spot = max(in_spot, sum(c["value"] or 0.0 for c in known["coins"]))
    long = sum(e["direction"] * d.cost_of(e) for e in future if e["coin"] != "PAXG") / s.eurusd if s.eurusd else None
    parts = {k: {"open": len(rows), "risk_eur": sum(map(d.risk_of, rows)) / s.eurusd if s.eurusd else None} for k, rows in (("futures", future), ("spot", coins))}
    return {"money": money, "parts": parts, "coins_eur": in_spot, "fall_eur": FALL * (long + in_spot) if s.eurusd else None, "fall": FALL, "equity_eur": equity / s.eurusd if equity and s.eurusd else None, "open": len(held),
            "risk_eur": risk / s.eurusd if s.eurusd else None, "risk_share": risk / equity if equity else None,
            "risk_limit": limits.risk_per_trade, "leverage": notional / equity if equity else None, "leverage_limit": limits.max_leverage}


def _margins(s: Scene) -> Dict[str, Any]:
    return {c: s.market(c).margin for c in CONTRACTS}


def next_closure(now: int) -> int:
    t = now // HOUR * HOUR + HOUR
    while not in_weekly_closure(t):
        t += HOUR
    return t


def feed(s: Scene) -> Dict[str, Any]:
    """Is the data good enough to act on?"""
    newest = max((x["ts"] for x in s.snapshots.values()), default=None)
    return {"last": newest, "stale": newest is None or s.clock - newest > STALE, "coins": len(s.snapshots)}


# Signals ------------------------------------------------------------------------------------------
def signal_key(strategy: str, g: Signal) -> str:
    return "%s:%s:%d:%s" % (strategy, g.underlying, g.time, g.action)


def _open_for(strategy: str) -> int:
    return GRIDS[strategy]["timeframe"][0]


def active_signals(s: Scene) -> List[Tuple[str, Live, Signal]]:
    """Signals whose entry window is still open, newest first. Blocked ones are shown too, as blocked."""
    out = [(name, e, g) for name, e in s.engines.items() for g in e.out.signals
           if g.time <= s.now < g.time + _open_for(name)]
    return sorted(out, key=lambda x: (-x[2].time, x[0], x[2].underlying))


def describe(s: Scene, desk: Desk, strategy: str, engine: Live, g: Signal) -> Dict[str, Any]:
    """Every field of the signal format. Nothing here is a probability or a confidence."""
    slot = next(x for x in engine.slots if x.m.spec.underlying == g.underlying)
    base = {"key": signal_key(strategy, g), "label": s.label, "strategy": strategy, "coin": g.underlying, "contract": slot.m.spec.product_id,
            "action": g.action, "time": g.time, "price": g.reference_price, "expires": g.time + _open_for(strategy), "reason": g.reason,
            "against": g.against, "paused": strategy in s.paused, "history": history(s.past.get(strategy, ())),
            "paper": history(engine.out.trades)}
    if g.action == "EXIT":
        return base
    direction = 1 if g.action == "LONG" else -1
    low, high = entry_zone(g.reference_price, g.stop)
    hours = typical_hold(s.past.get(strategy, ()))
    base.update(direction=direction, stop=g.stop, target=g.target, zone=[low, high], blocked=g.blocked, accounts={})
    limits, m = desk.limits(s.clock), slot.m
    worst = high if direction > 0 else low      # sized for the worst price inside the entry zone, like the engine
    for money in ("paper", "real"):
        equity = account(s, desk, money)
        if equity is None:
            base["accounts"][money] = None
            continue
        halt = guard(s, desk, money)[0]
        veto = "STRATEGY_PAUSED" if strategy in s.paused else g.blocked if g.blocked == "UNHEALTHY_DATA" else s.vetoes.get(g.underlying)
        p = plan(m, direction, worst, g.stop, g.target, equity, d.open_risks(entries(s, desk), _margins(s), money), limits, s.now, hours, veto or halt)
        base["accounts"][money] = _money(p, s.eurusd)
    return base


def _money(p: Any, eurusd: Optional[float]) -> Dict[str, Any]:
    eur = (lambda x: x / eurusd) if eurusd else (lambda x: None)
    return {"contracts": p.contracts, "blocked": p.blocked, "notional_eur": eur(p.notional), "leverage": p.leverage, "margin_eur": eur(p.margin),
            "liquidation": p.liquidation, "stop_to_liquidation": p.stop_to_liquidation, "loss_eur": eur(p.loss), "fees_eur": eur(p.costs.fees),
            "slippage_eur": eur(p.costs.slippage), "funding_eur": eur(p.costs.funding), "cost_eur": eur(p.costs.total), "hours": p.costs.hours,
            "reward_to_risk": p.reward_to_risk}


# Screens ------------------------------------------------------------------------------------------
def today(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    settings = desk.settings(s.clock)
    coins = [c for c in settings["coins"] if s.label == REAL or c in s.candles] or list(s.candles)
    signals = [describe(s, desk, *x) for x in active_signals(s)]
    if s.label == REAL:
        signals = [x for x in signals if x["coin"] in coins and x["strategy"] not in settings["strategies_off"]]
    days = recorded_days(recording)
    why = None
    if not s.engines:
        why = "NO_STRATEGY_PASSED"
    elif not any(x["action"] != "EXIT" and any(p and not p["blocked"] for p in x["accounts"].values()) for x in signals):
        why = "NO_SETUP" if not signals else "ALL_BLOCKED"
    limits = []
    for money in ("paper", "real"):
        reason, until = guard(s, desk, money)
        if reason:
            limits.append({"money": money, "reason": reason, "until": until})
    return {"label": s.label, "now": s.clock, "stand_aside": why, "signals": signals, "days": days, "days_needed": QUOTE_DAYS, "feed": feed(s),
            "regimes": [{"coin": c, "regime": regime(s, c)} for c in coins], "limits": limits,
            "accounts": [exposure(s, desk, m) for m in ("paper", "real")], "paused": list(s.paused),
            "positions": _paper_positions(s), "next_check": (s.clock // FRAME + 1) * FRAME, "next_closure": next_closure(s.clock),
            "alerts": desk.recent_alerts(10) if s.label == REAL else []}


def signals(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """Both kinds of signal, apart: a future can be long or short with borrowed money, a coin can only be bought and sold.

    No spot strategy has passed a test, so that side is empty by rule. Spikes and ideas are not signals and don't belong here.
    """
    now = today(s, desk, recording, a)
    steps = [{"name": r["name"], "status": r["status"], "steps": _steps(r, now["days"])} for r in strategies(s, desk, recording, a)["rows"]]
    sent = desk.past_signals(20) if s.label == REAL else []
    current = {x["key"] for x in now["signals"]}
    return {"label": s.label, "accounts": now["accounts"],
            "futures": {"stand_aside": now["stand_aside"], "signals": now["signals"], "sent": [x for x in sent if x["key"] not in current], "next_check": now["next_check"],
                        "days": now["days"], "days_needed": now["days_needed"], "steps": steps},
            "spot": {"stand_aside": "NO_SPOT_STRATEGY", "signals": []}}


def _paper_positions(s: Scene) -> List[Dict[str, Any]]:
    return [{"strategy": name, "coin": m.spec.underlying, "direction": p.direction, "contracts": p.contracts, "entry": p.entry, "stop": p.stop,
             "target": p.target, "opened": p.opened, "price": m.bars[-1].close,
             "result_eur": m.spec.pnl(p.direction, p.contracts, p.entry, m.bars[-1].close) / s.eurusd if s.eurusd else None}
            for name, e in s.engines.items() for m, _, p in e.positions()]


def recorded_days(recording: Store) -> int:
    return min(recording.quote_days(c.product_id) for c in CONTRACTS.values())


def board(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """Everything on the first screen, taken from one moment."""
    out = today(s, desk, recording, a)
    shown = list(dict.fromkeys([x["coin"] for x in out["signals"]] + [r["coin"] for r in out["regimes"]]))[:2]
    recent = {c: [b for b in s.candles.get(c) or () if s.now - 2 * DAY <= b.start < s.now] for c in s.snapshots}
    out["market"] = [dict(r, trail=[b.close for b in recent[r["coin"]][-24:]]) for r in market(s, desk, recording, a)["rows"]]
    out["charts"] = [{"coin": c, "candles": [list(b) for b in _bars(s, c, 12)]} for c in shown]
    out["wave"] = {"coin": "BTC", "hours": [[b.start, b.close / b.open - 1] for b in recent.get("BTC", ())]}
    out["steps"] = [{"name": r["name"], "status": r["status"], "steps": _steps(r, out["days"])} for r in strategies(s, desk, recording, a)["rows"]]
    out["paper"] = _paper_total(s)
    return out


def _steps(r: Dict[str, Any], days: int) -> List[str]:
    """How far an idea has come: written, quotes recorded, tested on real prices, paper traded for long enough."""
    if r["status"] == "RESEARCH_ONLY":
        return []
    passed = r["status"] in ("PAPER", "PAUSED")
    done = [r["settings_tried"] > 0, passed or days >= QUOTE_DAYS, passed,
            r["paper_days"] >= PAPER_NEEDS["days"] and r["paper"]["trades"] >= PAPER_NEEDS["signals"]]
    reached = done.index(False) if False in done else len(done)
    return ["done" if i < reached else "now" if i == reached else "later" for i in range(len(done))]


def _paper_total(s: Scene) -> Optional[Dict[str, Any]]:
    """Paper trading of all strategies added up. Each one has an account of its own, so this is a sum, not one account."""
    if not s.engines or not s.eurusd:
        return None
    lines = [[p for p in e.out.equity if p[0] > (s.paper_since or 0)] for e in s.engines.values()]
    total: Dict[int, float] = {}
    for line in lines:
        for t, v in line:
            total[t] = total.get(t, 0.0) + (v - PAPER_USD) / s.eurusd
    points = sorted(total.items())
    best = fall = 0.0
    for _, v in points:
        best = max(best, v)
        fall = max(fall, best - v)
    closed = sorted(((t.closed, name, t) for name, e in s.engines.items() for t in e.out.trades), key=lambda x: x[:2], reverse=True)
    return {"result_eur": points[-1][1] if points else 0.0, "fall_eur": fall, "line": _line(points), "trades": len(closed), "since": s.paper_since,
            "wins": sum(t.net > 0 for _, _, t in closed),
            "last": [{"strategy": name, "coin": t.underlying, "direction": t.direction, "entry": t.entry, "exit": t.exit, "closed": ts,
                      "result_eur": t.net / s.eurusd} for ts, name, t in closed[:4]]}


def signal(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    for name, e in s.engines.items():
        for g in e.out.signals:
            if signal_key(name, g) == a["key"]:
                out = describe(s, desk, name, e, g)
                out["candles"] = [list(b) for b in _bars(s, g.underlying, 20)]
                out["expired"] = s.clock >= out["expires"]
                return out
    kept = desk.signal(a["key"]) if s.label == REAL else None
    if kept:  # no longer in the replay, for example because Coinbase corrected a candle: show it as it was sent
        return dict(kept, candles=[list(b) for b in _bars(s, kept["coin"], 20)], expired=s.clock >= kept["expires"], withdrawn=True)
    raise Refused("NO_SUCH_SIGNAL")


def market(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    rows = []
    for coin in s.snapshots:
        x, bars = s.snapshots[coin], _bars(s, coin)
        moved = [b for b in s.candles.get(coin) or () if b.start <= s.now - DAY]
        rows.append({"coin": coin, "contract": x["product_id"], "price": x["last"], "ts": x["ts"], "stale": s.clock - x["ts"] > STALE,
                     "change": x["last"] / moved[-1].close - 1 if moved and s.now - moved[-1].start < 2 * DAY else None,
                     "funding": x["funding_rate"], "basis": x["last"] / x["index_price"] - 1 if x["index_price"] else None,
                     "spread_bps": x["spread_bps"], "open_interest": _usd(coin, x["open_interest"], x["last"]),
                     "volume": _usd(coin, x["volume_24h"], x["last"]), "volatility": atr(bars[-21:]) / bars[-1].close if len(bars) > 20 else None,
                     "regime": regime(s, coin)})
    return {"label": s.label, "rows": rows, "feed": feed(s), "mine": desk.settings(s.clock)["coins"]}


def _usd(coin: str, contracts: Optional[float], price: float) -> Optional[float]:
    return contracts * CONTRACTS[coin].size * price if contracts is not None else None


def coin(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    name = _coin(a)
    row = next((r for r in market(s, desk, recording, a)["rows"] if r["coin"] == name), None)
    since = s.clock - 14 * DAY
    out: Dict[str, Any] = {"label": s.label, "coin": name, "row": row, "size": CONTRACTS[name].size, "tick": CONTRACTS[name].tick,
                           "spot": name in spot.every(desk),
                           "candles": [list(b) for b in _bars(s, name, 20)],
                           "funding": [[t, r] for t, r in sorted(s.funding.get(name, {}).items()) if t >= since],
                           "open_interest": [], "basis": [], "margin": None, "problems": []}
    x = s.snapshots.get(name)
    if x:
        out["margin"] = {"long": x["overnight_long"], "short": x["overnight_short"]}
    if s.label == REAL:
        out["problems"] = _problems(s, name)
        for r in recording.db.execute("SELECT max(ts), avg(open_interest), avg(last / index_price - 1) FROM snapshots WHERE product_id=? AND ts>=? "
                                      "GROUP BY CAST(ts AS INTEGER) / 3600 ORDER BY 1", (CONTRACTS[name].product_id, since)):
            if r[1] is not None:
                out["open_interest"].append([r[0], r[1] * CONTRACTS[name].size])
            if r[2] is not None:
                out["basis"].append([r[0], r[2]])
    return out


def _problems(s: Scene, name: str) -> List[str]:
    """Why this coin could not be traded now."""
    recent = [b for b in s.candles.get(name) or () if b.start >= s.now - 3 * DAY]
    faults = {i.code for i in blocking(check_series(recent, HOUR)) if i.end > s.now - DAY}
    return sorted(faults | ({s.vetoes[name]} if name in s.vetoes else set()))


def _coin(a: Dict[str, Any]) -> str:
    if a.get("coin") not in CONTRACTS:
        raise Refused("BAD_COIN")
    return a["coin"]


def calculate(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """Size a trade, or show what a chosen number of contracts would mean."""
    name, direction = _coin(a), a.get("direction")
    if direction not in (1, -1):
        raise Refused("BAD_ENTRY")
    entry, stop = d._number(a, "entry"), d._number(a, "stop")
    if (entry - stop) * direction <= 0:
        raise Refused("BAD_STOP")
    if not s.eurusd:
        raise Refused("NO_EXCHANGE_RATE")
    equity = d._number(a, "equity_eur") * s.eurusd
    limits, m = desk.limits(s.clock), s.market(name)
    spec, p = m.spec, plan(m, direction, entry, stop, None, equity, [], limits, s.clock, typical_hold(()))
    fill = m.costs.fill(spec, direction, entry)
    loss_one = loss_per_contract(spec, direction, fill, stop, m.costs)
    needs = max(loss_one / limits.risk_per_trade, spec.notional(fill) / limits.max_leverage,
                spec.notional(fill) * assumed_gap(name) / (limits.gap_share * limits.max_drawdown))
    out = {"label": s.label, "plan": _money(p, s.eurusd), "one_contract_eur": spec.notional(entry) / s.eurusd, "smallest_account_eur": needs / s.eurusd,
           "loss_one_eur": loss_one / s.eurusd, "eurusd": s.eurusd, "quoted": name in s.snapshots}
    n = a.get("contracts") or p.contracts
    if not isinstance(n, int) or isinstance(n, bool) or not 0 <= n <= 1_000_000:
        raise Refused("BAD_CONTRACTS")
    out["what_if"] = [_what_if(m, direction, n, entry, x, equity, s.eurusd) for x in a.get("moves", (-0.3, -0.2, -0.1, -0.05, 0.05, 0.1, 0.2, 0.3))] if n else []
    out["contracts"] = n
    if n:
        out["loss_share"] = n * loss_one / equity
        out["leverage"] = n * spec.notional(entry) / equity
    return out


def _what_if(m: Any, direction: int, n: int, entry: float, move: float, equity: float, eurusd: float) -> Dict[str, Any]:
    if not isinstance(move, (int, float)) or not -1 < move <= 10:
        raise Refused("BAD_MOVE")
    price = entry * (1 + move)
    pnl = m.spec.pnl(direction, n, entry, price) - 2 * m.costs.fee(m.spec, n, entry)
    left = equity + pnl
    needed = m.margin.rate(direction) * m.spec.notional(price, n)
    return {"move": move, "price": price, "result_eur": pnl / eurusd, "share": pnl / equity,
            "liquidated": left <= 0 or needed / left >= m.margin.close_out_ratio}


def strategies(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    off = desk.settings(s.clock)["strategies_off"]
    rows = []
    for name in IDEAS:
        chosen = next((x for x in s.approved if x.strategy == name), None)
        engine = s.engines.get(name)
        status = ("WAITS_FOR_HISTORY" if name == "D-crowded" else "RESEARCH_ONLY" if name == "E-basis" else "NOT_TESTED" if not chosen
                  else "PAUSED" if name in s.paused else "PAPER")
        rows.append({"name": name, "status": status, "on": name not in off, "params": chosen.params if chosen else None,
                     "settings_tried": math.prod(len(v) for v in GRIDS[name].values()) if name in GRIDS else 0,
                     "past": history(s.past.get(name, ())), "paper": history(engine.out.trades if engine else ()),
                     "paper_days": (s.now - s.paper_since) // DAY if engine and s.paper_since else 0})
    return {"label": s.label, "rows": rows, "days": recorded_days(recording), "days_needed": QUOTE_DAYS, "paper_needs": PAPER_NEEDS}


def _line(points: Sequence[Tuple[int, float]], most: int = 160) -> List[List[float]]:
    step = max(1, len(points) // most)
    kept = list(points[::-step])[::-1] if points else []
    return [[t, v] for t, v in kept]


def _curve(points: Sequence[Tuple[int, float]], start: float) -> Dict[str, Any]:
    returns = daily_returns(start, points)
    return {"line": _line([(t, v / start - 1) for t, v in points]), "return": points[-1][1] / start - 1 if points else None,
            "drawdown": drawdown([start] + [v for _, v in points]), "sharpe": sharpe(returns)}


def performance(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    mine = entries(s, desk)
    out: Dict[str, Any] = {"label": s.label, "since": s.paper_since, "curves": {}, "strategies": [], "mine": {}}
    for name, e in s.engines.items():
        points = [p for p in e.out.equity if p[0] > (s.paper_since or 0)]
        if points:
            out["curves"][name] = _curve(points, PAPER_USD)
        out["strategies"].append(dict(history(e.out.trades), name=name, funding_eur=_eur(sum(t.funding for t in e.out.trades), s),
                                      fees_eur=_eur(sum(t.fees for t in e.out.trades), s), net_eur=_eur(sum(t.net for t in e.out.trades), s)))
    for name, points in s.benchmarks.items():
        out["curves"][name] = _curve(points, 1.0)
    for money in ("paper", "real"):
        done = [e for e in mine if e.get("closed") and e["money"] == money]
        results = [d.result_eur(e) for e in done]
        bad = [r for r, e in zip(results, done) if e["flags"] or e.get("broke")]
        unchecked = [r for r, e in zip(results, done) if e.get("before") and not e["flags"] and not e.get("broke")]     # older than the connection to Coinbase
        by_flag: Dict[str, List[float]] = {}
        for r, e in zip(results, done):
            for f in e["flags"] + (["ADMITTED"] if e.get("broke") else []):
                by_flag.setdefault(f, []).append(r)
        by_mood: Dict[str, List[float]] = {}
        for r, e in zip(results, done):
            by_mood.setdefault(e.get("emotion") or "none", []).append(r)
        out["mine"][money] = {"trades": len(done), "result_eur": sum(results), "wins": sum(r > 0 for r in results),
                              "followed_eur": sum(results) - sum(bad) - sum(unchecked), "unchecked": len(unchecked), "unchecked_eur": sum(unchecked), "mistakes": len(bad), "mistakes_eur": sum(bad),
                              "funding_eur": sum(e["funding"] / e["eurusd"] for e in done), "fees_eur": sum(e["fees"] / e["eurusd"] for e in done),
                              "by_flag": {k: [len(v), sum(v)] for k, v in sorted(by_flag.items())},
                              "by_mood": {k: [len(v), sum(v)] for k, v in sorted(by_mood.items())}}
    out["skipped"] = sum(e["kind"] == "skipped" for e in mine)
    return out


def _eur(x: float, s: Scene) -> Optional[float]:
    return x / s.eurusd if s.eurusd else None


# Journal ------------------------------------------------------------------------------------------
def journal(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    mine = entries(s, desk)
    if s.journal is None:                    # trades read from Coinbase are older than the moment they were added
        mine = sorted(mine, key=lambda e: (e["created"], e["id"]))
    rows = [dict(e, result_eur=d.result_eur(e)) for e in mine][::-1]
    return {"label": s.label, "rows": rows, "read_only": s.journal is not None}


def _own(s: Scene) -> None:
    if s.journal is not None:
        raise Refused("MADE_UP_IS_READ_ONLY")


def journal_add(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    _own(s)
    money = a["entry"].get("money") or "paper"
    return {"id": d.add_entry(desk, a["entry"], s.clock, s.eurusd, account(s, desk, money), guard(s, desk, money)[0])}


def journal_stop(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    _own(s)
    d.move_stop(desk, a["id"], a.get("stop"), account(s, desk, "real"))
    return {}


def journal_note(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    if desk.get("set.demo", False):
        raise Refused("MADE_UP_IS_READ_ONLY")
    d.note_entry(desk, a["id"], a.get("emotion"), a.get("note"), a.get("broke"))
    return {}


def journal_close(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    _own(s)
    d.close_entry(desk, a["id"], a.get("exit"), a.get("fees"), a.get("funding"), s.clock, s.eurusd, a.get("emotion"), a.get("broke"))
    return {"result_eur": d.result_eur(desk.entry(a["id"]))}


def journal_delete(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    _own(s)
    key = next((e.get("coinbase") for e in desk.entries() if e["id"] == a["id"]), None)
    if key:                                  # or the next look at the account would bring it back
        desk.put("account.hidden", desk.get("account.hidden", []) + [key])
    desk.remove(a["id"])
    return {}


def reviewed(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """The owner has reviewed a 10% drawdown. Trading may start again a day later."""
    _own(s)
    if a.get("money") not in ("paper", "real") or guard(s, desk, a["money"])[0] != "DRAWDOWN_HALT":
        raise Refused("NOTHING_TO_REVIEW")
    desk.put("reviewed." + a["money"], s.clock)
    return {}


# The owner's Coinbase account, as a view-only key shows it ----------------------------------------
def own_account(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    known, fx = desk.get("account"), desk.get("eurusd")
    if not known:
        return {"known": None}
    rate, pairs = fx["rate"] if fx else None, spot.every(desk)
    whole = known.get("ts") and "futures" not in known["missing"]      # without the futures account the total would be too low
    equity, spot_ = own.equity_eur(known.get("cash"), known.get("futures"), rate) if whole else None, own.spot_eur(known, rate)
    return {"known": known, "eurusd": rate, "spot": spot_, "bare": own_stops.without(desk, s.clock), "stops": own_stops.known(desk, s.clock), "pairs": [c["coin"] for c in (spot_ or {"coins": []})["coins"] if c["coin"] in pairs], "ends": spot.ends(desk), "equity_eur": equity, "size_eur": own.size_eur(equity, spot_),
            "total_eur": None if equity is None or spot_ is None else equity + sum(c["value"] or 0.0 for c in spot_["coins"]),
            "setting_eur": desk.settings(s.clock)["equity_eur"], "from_coinbase": sum(1 for e in desk.entries() if e.get("coinbase"))}


def stops(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """The coins in the owner's account, each with its stop alert or without one."""
    return own_stops.view(desk, s.clock, d.follows_live(desk.settings(s.clock)))


def stop_set(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    return own_stops.change(desk, a.get("coin", ""), a.get("price"), s.clock)


# Coinbase spot ------------------------------------------------------------------------------------
def spot_market(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """The coins that are watched for spikes, with what a small round trip in each costs."""
    known, costs, fee, last = desk.get("spot.list"), desk.get("spot.costs", {}), spot.fee(desk), spot.ends(desk)
    rows = []
    for c in (known or {"coins": []})["coins"]:
        book = (costs.get(c["coin"]) or {}).get("share")
        rows.append(dict(c, ends=last.get(c["coin"]), book=book, even=None if book is None else break_even(book, fee["share"]), sold_in=spot.sold_in(desk, c["coin"]),
                         dear=book is not None and book > spot.DEAR, unknown=book is None))
    return {"label": REAL, "ts": known and known["ts"], "rows": rows, "fee": fee, "size": spot.TRIAL_USD, "least_day_usd": RULES.least_day_usd}


def search(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """Every coin that has a page: all dollar pairs, however quiet, and the futures."""
    known, last = spot.every(desk), spot.ends(desk)
    watched = {c["coin"] for c in (desk.get("spot.list") or {"coins": []})["coins"]}
    rows = [{**{k: c[k] for k in ("coin", "name", "price", "change", "day_usd")}, "futures": coin in CONTRACTS, "spot": True, "watched": coin in watched, "ends": last.get(coin)}
            for coin, c in known.items()]
    for coin, contract in CONTRACTS.items():
        if coin not in known:
            x = recording.db.execute("SELECT last FROM snapshots WHERE product_id=? ORDER BY ts DESC LIMIT 1", (contract.product_id,)).fetchone()
            rows.append({"coin": coin, "name": "", "price": x[0] if x else None, "change": None, "day_usd": None, "futures": True, "spot": False, "watched": False, "ends": None})
    return {"label": REAL, "ts": (desk.get("spot.all") or {}).get("ts"), "rows": rows}


def _live(desk: Desk, now: float) -> Tuple[Optional[Dict[str, Any]], float]:
    """How well the live watch works, and what time it is."""
    fast = desk.get("fast")
    if fast:
        now -= fast.get("lag", 0)                      # Coinbase's time: the phone's own clock may be wrong
        since = max(fast["since"], now - DAY)
        if fast["last"] and not fast.get("paused") and now - fast["last"] > 60:       # it is away right now
            fast["gaps"] = fast["gaps"] + [[fast["last"], now - fast["last"]]]
        away = [min(b, g[0] + g[1]) - max(since, g[0]) for g in fast["gaps"] for b in (now,) if g[0] + g[1] > since]
        fast = {"last": fast["last"], "paused": bool(fast.get("paused")), "coins": fast["coins"], "since": since,
                "share": max(0.0, 1 - sum(away) / max(1.0, now - since)), "longest": max(away, default=0.0)}
    return fast, now


def bursts(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """The last reading of every coin's trading, and the bursts that the live watch has seen."""
    fast, now = _live(desk, s.clock)
    settings = desk.settings(s.clock)
    return dict(volume.view(desk), on=settings["volume_alerts"], live=d.follows_live(settings), fast=fast, seen=desk.spikes(int(now) - 30 * DAY, 50, "bursts"), watched=len((desk.get("spot.list") or {"coins": []})["coins"]),
                times=d.VOLUME_TIMES, from_times=volume.UNUSUAL, least_usd=volume.LEAST_USD, least_day_usd=RULES.least_day_usd, now=now)


def spikes(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """How well the watch works, and what it has seen."""
    fast, now = _live(desk, s.clock)
    settings = desk.settings(now)
    return {"on": settings["spikes"], "fast": fast, "practice": desk.get("fast.practice"), "rows": desk.spikes(now - 30 * DAY, 50),
            "risen": spot.why_not_told(desk, now, bool(fast and now - fast["since"] >= DAY - HOUR and fast["share"] > 0.99)), "risen_at": (desk.get("spot.list") or {}).get("ts"), "rules": RULES._replace(rise=settings["spike_rise"])._asdict(),
            "rises": RISES, "exits": {k: v._asdict() for k, v in EXITS.items()}, "watched": len((desk.get("spot.list") or {"coins": []})["coins"]), "fee": spot.fee(desk),
            "budget": settings["spot_budget_usd"], "now": now}


def scorecard(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """What became of the alerts, an hour and a day later."""
    return score.view(desk, s.clock, "bursts" if a.get("of") == "bursts" else "spikes")


def urges(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """The coins the owner was tempted to buy, and what that would have brought."""
    return tempted.view(desk, s.clock)


def urge(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    return tempted.add(desk, a.get("coin"), s.clock)


def urge_feel(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    return tempted.feel(desk, a.get("id"), a.get("mood"))


def urge_delete(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    desk.delete_urge(a["id"])
    return {}


def practise(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """One practice alert, a minute from now, so that the owner can put the phone away first."""
    if not desk.settings(s.clock)["spikes"]:
        raise Refused("SPIKES_ARE_OFF")
    desk.put("fast.practice", {"at": time.time() + 60})
    return {}


def spot_plan(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """What a purchase of this coin would risk and cost, before the owner writes it down."""
    name = a.get("coin")
    listed = next((x for x in (desk.get("spot.list") or {"coins": []})["coins"] if x["coin"] == name), None)
    c = listed or spot.every(desk).get(name)
    seen = next((x for x in desk.spikes(s.clock - 30 * DAY, 500) if x["coin"] == name and a.get("spike") in (None, x["id"])), None)
    burst = next((x for x in desk.spikes(s.clock - 30 * DAY, 500, "bursts") if x["coin"] == name and x["id"] == a.get("volume")), None)
    if not c and not seen and not burst:
        raise Refused("NO_SUCH_COIN")
    settings, fee = desk.settings(s.clock), spot.fee(desk)
    book = seen["cost"] if seen and seen["cost"] is not None else (desk.get("spot.costs", {}).get(name) or {}).get("share")
    exits = {k: dict(v._asdict(), loss=-after_costs(first_stop(1.0, v) - 1, book or 0.0, fee["share"]), most={m: spot.most(desk, s.clock, m, book or 0.0, k) for m in ("paper", "real")})
             for k, v in EXITS.items()}
    return {"coin": name, "watched": listed is not None, "least_day_usd": RULES.least_day_usd, "futures": name in CONTRACTS, "ends": spot.ends(desk).get(name), "row": c, "spike": seen, "burst": burst, "book": book, "even": break_even(book or 0.0, fee["share"]), "fee": fee, "sold_in": spot.sold_in(desk, name), "exits": exits,
            "exit": settings["spike_exit"], "budget": settings["spot_budget_usd"], "halt": {m: guard(s, desk, m)[0] for m in ("paper", "real")}, "read_only": s.journal is not None}


def buy_check(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """What speaks against buying this coin now, for this much, with this stop."""
    return buycheck.answer(desk, a.get("coin", ""), a.get("usd"), a.get("stop"), s.clock, guard(s, desk, "real")[0])


def spot_buy(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    _own(s)
    if a.get("money") not in ("paper", "real"):
        raise Refused("BAD_MONEY")
    if not s.eurusd:
        raise Refused("NO_EXCHANGE_RATE")
    plan = spot_plan(s, desk, recording, a)
    if a.get("exit_rule") not in EXITS:
        raise Refused("BAD_ENTRY")
    return {"id": d.buy_spot(desk, a["coin"], a.get("price"), a.get("usd"), a["money"], a["exit_rule"], plan["spike"] and plan["spike"]["id"], s.clock, s.eurusd,
                             plan["budget"], plan["exits"][a["exit_rule"]]["most"][a["money"]], plan["halt"][a["money"]])}


def ideas(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """Why some coins could succeed, and what following them on paper has brought so far."""
    known, last = thoughts.texts(desk), spot.ends(desk)
    listed = [c["coin"] for c in (desk.get("spot.list") or {"coins": []})["coins"]]
    paper, written = desk.get("ideas.paper", {}), {i["coin"]: i for i in known["ideas"]}
    gone = [{"coin": c, "name": c, "group": p["group"], "follow": p["at"], "sources": []} for c, p in paper.items() if c not in written]
    rows = [dict(i, ends=last.get(i["coin"]), sold_in=spot.sold_in(desk, i["coin"]), listed=i["coin"] in listed, paper=thoughts.result(desk, i["coin"])) for i in known["ideas"] + gone]
    return {"label": REAL, "updated": known["updated"], "rows": rows, "groups": {g: thoughts.group(desk, g, s.clock) for g in thoughts.GROUPS}, "line": _line([(t, x) for t, x, _ in desk.get("ideas.line", [])]),
            "btc_line": _line([(t, x) for t, _, x in desk.get("ideas.line", [])]), "stake": thoughts.STAKE_USD, "fee": spot.fee(desk), "now": s.clock}


# Settings -----------------------------------------------------------------------------------------
def settings(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    fx = desk.get("eurusd")
    return {"values": desk.settings(s.clock), "caps": d.CAPS, "coins": list(CONTRACTS), "eurusd": fx, "made_up_eurusd": DEMO_EURUSD, "delay": d.LOOSEN_DELAY,
            "email_problem": desk.get("email_problem")}


def change(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    desk.change(a["key"], a["value"], s.clock)
    return {}


def backup(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    return desk.dump()


def backup_file(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    """What the weekly backup encrypts: the same as app/src/backup.ts puts into its file."""
    text = json.dumps(desk.dump())
    manifest = {"app": "ie.cybercorvus.cryptoniansignal", "version": a["version"], "created": datetime.fromtimestamp(s.clock, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                "sha256": hashlib.sha256(text.encode()).hexdigest()}
    return {"text": json.dumps({"manifest": manifest, "text": text})}


def restore(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    try:
        desk.load_dump(a["data"], s.clock)
    except (KeyError, TypeError, AttributeError) as e:
        raise Refused("NOT_A_BACKUP") from e
    return {}


def forget(s: Scene, desk: Desk, recording: Store, a: Dict[str, Any]) -> Dict[str, Any]:
    desk.forget_everything()
    return {}


VIEWS: Dict[str, Callable[[Scene, Desk, Store, Dict[str, Any]], Dict[str, Any]]] = {f.__name__: f for f in (
    today, board, signals, signal, market, coin, calculate, strategies, performance, journal, journal_add, journal_stop, journal_note, journal_close,
    journal_delete, own_account, stops, stop_set, spot_market, search, ideas, spikes, bursts, scorecard, urges, urge, urge_feel, urge_delete, practise, spot_plan, spot_buy, buy_check,
    reviewed, settings, change, backup, backup_file, restore, forget)}


def call(recording_path: str, desk_path: str, view: str, arguments: str, clock: Optional[float] = None) -> str:
    """The one entrance. Known problems come back as {"error": code}, never as a crash."""
    recording, desk = Store(recording_path), Desk(desk_path)
    try:
        if view == "check":
            from .selfcheck import check
            return json.dumps(check())
        if view not in VIEWS:
            raise Refused("NO_SUCH_VIEW")
        return json.dumps(VIEWS[view](get_scene(recording, desk, clock, view), desk, recording, json.loads(arguments or "{}")), allow_nan=False)
    except Refused as e:
        return json.dumps({"error": str(e)})
    finally:
        recording.close()
        desk.close()
