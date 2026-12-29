"""The work done after each recording pass: fetch candles, replay paper trading, raise alerts, send emails.

It runs after the recorder has saved its quotes and never touches the recording. Nothing here is urgent:
strategies use 4h candles. What is urgent is in fast.py. An alert can still be late or missing, so it never replaces a stop order at the exchange.
"""
from __future__ import annotations

import datetime as dt
import http.client
import json
import re
import time
import urllib.error
import urllib.request
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple
from zoneinfo import ZoneInfo

from . import account as own
from . import desk as d
from . import euro, ideas, score, spot, stops, urges
from .app import active_signals, describe, guard, next_closure
from .approved import APPROVED, Approved
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError
from .contracts import CONTRACTS
from .desk import Desk
from .phone import Connection
from .scene import Scene, real
from .store import Store

HISTORY = 45 * DAY           # enough 4h candles for the slowest strategy, with room to spare
BUDGET = 90                  # seconds for one pass; what is left waits for the next one
RESEND = "https://api.resend.com/emails"

TEXTS = {
    "en": {
        "LONG": "Paper LONG {coin}", "SHORT": "Paper SHORT {coin}", "EXIT": "Paper EXIT {coin}",
        "entry": "{strategy}. Enter between {low} and {high}, stop {stop}, valid until {until}. Paper trade: {contracts} contracts, about €{loss} lost at the stop.",
        "exit": "{strategy}: {reason}.",
        "real_ok": " Your own account could hold {contracts}.", "real_no": " Your own account: do not take it. It breaks your risk limits.",
        "late": " This alert is {minutes} minutes late.",
        "DAILY_LOSS_LIMIT": "Stand aside: daily loss limit", "WEEKLY_LOSS_LIMIT": "Stand aside: weekly loss limit",
        "DRAWDOWN_HALT": "Stand aside: 10% drawdown", "until": "No new trades until {until}.",
        "review": "Stop trading and review what happened. The app explains how to continue.",
        "stop_title": "{coin} has reached your stop", "stop": "Price {price}, your stop {stop}. If you have no stop order at Coinbase, act now.",
        "funding_title": "Funding on {coin} is expensive", "funding": "At the current rate your position pays about €{cost} over the next day.",
        "margin_title": "Margin on {coin} went up", "margin": "Overnight margin for your position is now {now}. It was {before} when you opened it.",
        "closure_title": "Trading pauses soon", "closure": "Coinbase closes these contracts for an hour from {time}. Your stop can't fill until it reopens.",
        "key_title": "Coinbase key deleted", "key": "The key in this app can now trade or move money, so the app deleted it. Delete it at Coinbase too, and create one that can only view.",
        "volume_title": "{coin}: {times} times its usual volume",
        "volume_up": "{usd} traded in 5 minutes while the price rose {change}. Now {price}. This is news, not a buy signal: large volume does not say where the price goes next.",
        "volume_down": "{usd} traded in 5 minutes while the price fell {change}: heavy selling. Now {price}. This is news, not a signal: large volume does not say where the price goes next.",
        "volume_flat": "{usd} traded in 5 minutes, but the price hardly moved. Now {price}. This is news, not a signal: large volume does not say where the price goes next.",
        "spike_title": "{coin} is up {rise} in 5 minutes",
        "spike": "Now {price}. {usd} traded in those 5 minutes, {times} times the usual. This is news, not a buy signal: on past prices, buying spikes like this lost money on average.",
        "spike_costs": " It must rise another {even} just to pay both fees and the spread.", "spike_most": " Your limits allow at most {most}.", "spike_none": " Your limits allow no purchase now.",
        "spike_ends_at": "Warning: Coinbase says it stops trading this coin on {time}. After that you can't sell it there. ", "spike_ends": "Warning: Coinbase says it will stop trading this coin. After that you can't sell it there. ",
        "spike_halt": " Your loss limit is in force: no new trades.",
        "exit_STOP": "{coin} has fallen to your stop", "exit_TRAIL": "{coin} has turned back from its high", "exit_TARGET": "{coin} has reached your target", "exit_TIME": "Your hour in {coin} is over",
        "exit_body": "Price {price}, you bought at {entry}. Selling now would leave about {left} after costs. The app can't sell for you: do it at Coinbase, then write it in the journal.",
        "exit_paper": "Price {price}, bought at {entry} on paper. Selling now would leave about {left} after costs. Close it in the journal.",
        "practice_title": "Practice spike alert", "practice": "This is a practice. It went the same way as a real spike alert. The spike screen shows how long it took.",
        "test_title": "Test alert", "test": "This is a test. Alerts from this phone work.",
        "offer_title": "No stop alert for these coins", "offer": "{coins}. Choose a price for each, and the app tells you when it is reached. That is no stop order: only Coinbase can sell for you.",
        "footer": "Alerts can arrive late or not at all. They are not a stop order.",
    },
    "ro": {
        "LONG": "LONG pe hârtie {coin}", "SHORT": "SHORT pe hârtie {coin}", "EXIT": "IEȘIRE pe hârtie {coin}",
        "entry": "{strategy}. Intrare între {low} și {high}, stop {stop}, valabil până la {until}. Pe hârtie: {contracts} contracte, circa €{loss} pierdere la stop.",
        "exit": "{strategy}: ieșire după regula strategiei.",
        "real_ok": " Contul tău ar putea ține {contracts}.", "real_no": " Contul tău: nu intra. Depășește limitele tale de risc.",
        "late": " Această alertă a întârziat {minutes} minute.",
        "DAILY_LOSS_LIMIT": "Stai deoparte: limita zilnică de pierdere", "WEEKLY_LOSS_LIMIT": "Stai deoparte: limita săptămânală de pierdere",
        "DRAWDOWN_HALT": "Stai deoparte: scădere de 10%", "until": "Nicio tranzacție nouă până la {until}.",
        "review": "Oprește tranzacționarea și analizează ce s-a întâmplat. Aplicația explică cum poți continua.",
        "stop_title": "{coin} a ajuns la stopul tău", "stop": "Preț {price}, stopul tău {stop}. Dacă nu ai un ordin stop la Coinbase, acționează acum.",
        "funding_title": "Finanțarea pe {coin} este scumpă", "funding": "La rata actuală, poziția ta plătește circa €{cost} în următoarea zi.",
        "margin_title": "Marja pentru {coin} a crescut", "margin": "Marja peste noapte pentru poziția ta este acum {now}. Era {before} când ai deschis-o.",
        "closure_title": "Tranzacționarea se întrerupe în curând", "closure": "Coinbase închide aceste contracte pentru o oră de la {time}. Stopul tău nu se poate executa până la redeschidere.",
        "key_title": "Cheia Coinbase a fost ștearsă", "key": "Cheia din aplicație poate acum să tranzacționeze sau să mute bani, așa că aplicația a șters-o. Șterge-o și la Coinbase și creează una care poate doar să vadă.",
        "volume_title": "{coin}: {times}× volumul obișnuit",
        "volume_up": "S-au tranzacționat {usd} în 5 minute, iar prețul a crescut cu {change}. Acum {price}. Este o știre, nu un semnal de cumpărare: volumul mare nu spune încotro merge prețul.",
        "volume_down": "S-au tranzacționat {usd} în 5 minute, iar prețul a scăzut cu {change}: se vinde masiv. Acum {price}. Este o știre, nu un semnal: volumul mare nu spune încotro merge prețul.",
        "volume_flat": "S-au tranzacționat {usd} în 5 minute, dar prețul abia s-a mișcat. Acum {price}. Este o știre, nu un semnal: volumul mare nu spune încotro merge prețul.",
        "spike_title": "{coin} a crescut cu {rise} în 5 minute",
        "spike": "Acum {price}. În aceste 5 minute s-au tranzacționat {usd}, de {times} ori mai mult ca de obicei. Este o știre, nu un semnal de cumpărare: pe prețuri trecute, cumpărarea la astfel de salturi a pierdut bani în medie.",
        "spike_costs": " Trebuie să mai crească cu {even} doar ca să acopere ambele comisioane și spreadul.", "spike_most": " Limitele tale permit cel mult {most}.", "spike_none": " Limitele tale nu permit nicio cumpărare acum.",
        "spike_ends_at": "Atenție: Coinbase anunță că oprește tranzacționarea acestei monede pe {time}. După aceea nu o mai poți vinde acolo. ", "spike_ends": "Atenție: Coinbase anunță că va opri tranzacționarea acestei monede. După aceea nu o mai poți vinde acolo. ",
        "spike_halt": " Limita ta de pierdere este activă: fără tranzacții noi.",
        "exit_STOP": "{coin} a scăzut la stopul tău", "exit_TRAIL": "{coin} s-a întors de la maxim", "exit_TARGET": "{coin} a atins ținta ta", "exit_TIME": "Ora ta în {coin} s-a încheiat",
        "exit_body": "Preț {price}, ai cumpărat la {entry}. O vânzare acum ar lăsa circa {left} după costuri. Aplicația nu poate vinde în locul tău: vinde la Coinbase, apoi notează în jurnal.",
        "exit_paper": "Preț {price}, cumpărat la {entry} pe hârtie. O vânzare acum ar lăsa circa {left} după costuri. Închide tranzacția în jurnal.",
        "practice_title": "Alertă de salt, exercițiu", "practice": "Acesta este un exercițiu. A mers pe același drum ca o alertă reală. Ecranul salturilor arată cât a durat.",
        "test_title": "Alertă de test", "test": "Acesta este un test. Alertele de pe acest telefon funcționează.",
        "offer_title": "Fără alertă de stop pentru aceste monede", "offer": "{coins}. Alege un preț pentru fiecare, iar aplicația te anunță când este atins. Nu este un ordin stop: doar Coinbase poate vinde pentru tine.",
        "footer": "Alertele pot întârzia sau pot lipsi. Nu înlocuiesc un ordin stop.",
    },
}


class Phone:
    """Where the owner is: language and time zone, as the phone reports them."""

    def __init__(self, language: str = "en", zone: str = "UTC"):
        self.words = TEXTS["ro" if language.startswith("ro") else "en"]
        try:
            self.zone = ZoneInfo(zone)
        except Exception:  # an unknown zone name must not stop alerts
            self.zone = ZoneInfo("UTC")

    def time(self, ts: int) -> str:
        return dt.datetime.fromtimestamp(ts, self.zone).strftime("%d.%m %H:%M")

    def say(self, key: str, **values: Any) -> str:
        return self.words[key].format(**values)


def quiet_now(quiet: Dict[str, Any], phone: Phone, ts: int) -> bool:
    if not quiet.get("on"):
        return False
    now = dt.datetime.fromtimestamp(ts, phone.zone).strftime("%H:%M")
    a, b = quiet["from"], quiet["to"]
    return a <= now < b if a <= b else now >= a or now < b


# Data ----------------------------------------------------------------------------------------------
def update_candles(desk: Desk, source: CoinbasePublic, now: int, deadline: Callable[[], bool], first: Sequence[str] = ()) -> int:
    """Fetch hourly candles that are due. Returns how many coins are up to date."""
    done, failures = 0, 0
    for coin in list(first) + [c for c in CONTRACTS if c not in first]:
        product, hour = CONTRACTS[coin].product_id, now // HOUR * HOUR
        last = desk.last_candle(product)
        if last is not None and last >= hour - HOUR:
            done += 1
            continue
        if desk.get("tried." + coin) == now // 600 or failures >= 3 or deadline():
            continue  # a coin without trades in the last hour has no candle; ask again next pass
        try:
            # Two older hours are read again, in case Coinbase corrected them.
            start = max(now - HISTORY, last - 2 * HOUR) if last else now - HISTORY
            desk.save_candles(product, source.candles(product, start // HOUR * HOUR, hour), now)
            desk.put("tried." + coin, now // 600)
            failures = 0
            done += (desk.last_candle(product) or 0) >= hour - HOUR
        except DataError as e:
            failures += 1
            desk.log(now, product, "CANDLES_FAILED", str(e))
    with desk.db:
        if not APPROVED:  # paper trading replays every candle since its first day
            desk.db.execute("DELETE FROM candles WHERE start<?", (now - 2 * HISTORY,))
        desk.db.execute("DELETE FROM incidents WHERE ts<?", (now - 30 * DAY,))
    return done


def update_eurusd(desk: Desk, source: CoinbasePublic, now: int) -> None:
    """The dollar price of a euro, from Coinbase's own BTC prices in both currencies."""
    known = desk.get("eurusd")
    if known and now - known["ts"] < 6 * HOUR:
        return
    try:
        rate = source.price("BTC-USD") / source.price("BTC-EUR")
    except DataError as e:
        desk.log(now, "ALL", "EURUSD_FAILED", str(e))
        return
    if 0.5 < rate < 2.0:
        desk.put("eurusd", {"rate": rate, "ts": now})


# Alerts --------------------------------------------------------------------------------------------
Alert = Tuple[str, str, str]     # key, title, body


def signal_alerts(s: Scene, desk: Desk, phone: Phone) -> List[Alert]:
    settings, out = desk.settings(s.clock), []
    for name, engine, g in active_signals(s):
        if g.underlying not in settings["coins"] or name in settings["strategies_off"]:
            continue
        x = describe(s, desk, name, engine, g)
        late = (s.clock - g.time) // 60
        tail = phone.say("late", minutes=late) if late > 30 else ""
        if g.action == "EXIT":
            out.append((x["key"], phone.say("EXIT", coin=g.underlying), phone.say("exit", strategy=name, reason=euro.reason(g.reason, s.eurusd)) + tail))
            continue
        paper, own = x["accounts"]["paper"], x["accounts"]["real"]
        if paper is None or paper["blocked"]:
            continue
        desk.remember_signal(x["key"], g.time, x)
        body = phone.say("entry", strategy=name, low=euro.price(x["zone"][0], s.eurusd), high=euro.price(x["zone"][1], s.eurusd), stop=euro.price(g.stop, s.eurusd),
                         until=phone.time(x["expires"]), contracts=paper["contracts"], loss="%.0f" % (paper["loss_eur"] or 0))
        if own:
            body += phone.say("real_no") if own["blocked"] else phone.say("real_ok", contracts=own["contracts"])
        out.append((x["key"], phone.say(g.action, coin=g.underlying), body + tail))
    return out


def limit_alerts(s: Scene, desk: Desk, phone: Phone) -> List[Alert]:
    out = []
    for money in ("paper", "real"):
        reason, until = guard(s, desk, money)
        if reason in ("DAILY_LOSS_LIMIT", "WEEKLY_LOSS_LIMIT"):
            out.append(("%s:%s:%d" % (reason, money, until), phone.say(reason), phone.say("until", until=phone.time(until))))
        elif reason == "DRAWDOWN_HALT":
            out.append(("%s:%s:%s" % (reason, money, desk.get("reviewed." + money)), phone.say(reason), phone.say("review")))
    return out


def trade_alerts(s: Scene, desk: Desk, phone: Phone) -> List[Alert]:
    """Warnings about positions the owner wrote in the journal."""
    out: List[Alert] = []
    held = [e for e in d.open_trades(desk) if not d.is_spot(e)]      # spot coins are watched in fast.py
    for e in held:
        coin, side, x = e["coin"], e["direction"], s.snapshots.get(e["coin"])
        spec, id = CONTRACTS[coin], "trade:%d" % e["id"]
        if not x:
            continue
        since = [b for b in s.candles.get(coin) or () if b.start >= e["opened"]]
        worst = min([x["last"]] + [b.low for b in since]) if side > 0 else max([x["last"]] + [b.high for b in since])
        if e["stop"] is not None and (worst - e["stop"]) * side <= 0:
            out.append(("%s:stop:%s" % (id, e["stop"]), phone.say("stop_title", coin=coin), phone.say("stop", price=euro.price(x["last"], s.eurusd), stop=euro.price(e["stop"], s.eurusd))))
        notional = spec.notional(x["last"], int(e["contracts"]))
        cost = side * notional * (x["funding_rate"] or 0.0) * 24
        if cost > 0.1 * max(d.risk_of(e), 1e-9) and s.eurusd:
            out.append(("%s:funding:%d" % (id, s.clock // DAY), phone.say("funding_title", coin=coin), phone.say("funding", cost="%.2f" % (cost / s.eurusd))))
        rate, before = x["overnight_long" if side > 0 else "overnight_short"], desk.get("margin.%d" % e["id"])
        if rate and before is None:
            desk.put("margin.%d" % e["id"], rate)
        elif rate and rate > 1.1 * before:
            desk.put("margin.%d" % e["id"], rate)
            out.append(("%s:margin:%.4f" % (id, rate), phone.say("margin_title", coin=coin),
                        phone.say("margin", now="%.1f%%" % (100 * rate), before="%.1f%%" % (100 * before))))
    closure = next_closure(s.clock)
    if held and closure - s.clock <= 3 * HOUR:
        out.append(("closure:%d" % closure, phone.say("closure_title"), phone.say("closure", time=phone.time(closure))))
    return out


def own_coin_alerts(desk: Desk, phone: Phone, source: CoinbasePublic, now: int, deadline: Callable[[], bool]) -> List[Alert]:
    """Coins at Coinbase that have reached their stop, and an offer for those that have none."""
    out = [(stops.key(coin, s), phone.say("stop_title", coin=coin), phone.say("stop", price=euro.price(price, euro.rate(desk)), stop=euro.price(s["price"], euro.rate(desk)))) for coin, s, price in stops.check(desk, source, now, deadline)]
    bare = stops.offer(desk, now)
    if bare:
        out.append(("offer:%d" % now, phone.say("offer_title"), phone.say("offer", coins=", ".join(bare[:12]) + (" …" if len(bare) > 12 else ""))))
    return out


def collect(s: Scene, desk: Desk, phone: Phone, more: Sequence[Alert] = ()) -> List[Dict[str, Any]]:
    """New alerts only. Each is stored first, so a crash or a restart can lose one but never repeat it."""
    settings, found = desk.settings(s.clock), []
    if settings["alert_signals"]:
        found += signal_alerts(s, desk, phone)
    if settings["alert_warnings"]:
        found += limit_alerts(s, desk, phone) + trade_alerts(s, desk, phone) + list(more)
    quiet = quiet_now(settings["quiet"], phone, s.clock)
    return [{"key": k, "title": t, "body": b, "quiet": quiet, "route": "stops" if k.startswith(("own:", "offer:")) else ""} for k, t, b in found if desk.raise_alert(k, s.clock, t, b)]


# Email ---------------------------------------------------------------------------------------------
def key_ok(key: str) -> bool:
    return re.fullmatch(r"re_[A-Za-z0-9_]{10,80}", key or "") is not None


def address_ok(address: str) -> bool:
    return re.fullmatch(r"[^@\s,;<>\"]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}", address or "") is not None


def send_email(key: str, to: str, title: str, body: str, dedupe: str) -> None:
    """Through resend.com, with a key that can only send. The same `dedupe` is never sent twice within a day."""
    data = json.dumps({"from": "CryptonianSignal <onboarding@resend.dev>", "to": [to], "subject": title, "text": body}).encode()
    request = urllib.request.Request(RESEND, data=data, method="POST", headers={
        "Authorization": "Bearer " + key, "Content-Type": "application/json", "User-Agent": "research-client", "Idempotency-Key": dedupe[:256]})
    urllib.request.urlopen(request, timeout=15).close()


Sender = Callable[[str, str, str, str, str], None]


def mail_out(desk: Desk, key: str, to: str, phone: Phone, now: int, send: Sender = send_email) -> Optional[str]:
    """Send what has not been sent in the last day. Returns why it failed, or None."""
    if not (key_ok(key) and address_ok(to)):
        return None
    for a in desk.unmailed(now - DAY):
        try:
            send(key, to, a["title"], a["body"] + "\n\n" + phone.say("footer"), a["key"])
        except urllib.error.HTTPError as e:
            return "EMAIL_REFUSED_%d" % e.code
        except (OSError, http.client.HTTPException):
            return "EMAIL_NO_CONNECTION"
        desk.mark_mailed(a["key"])
    return None


# What the app calls ----------------------------------------------------------------------------------
def look(recording: Store, desk: Desk, source: CoinbasePublic, phone: Phone, key: str = "", to: str = "", clock: Callable[[], float] = time.time,
         approved: Sequence[Approved] = APPROVED, send: Sender = send_email) -> Dict[str, Any]:
    began, now = time.monotonic(), int(clock())
    update_eurusd(desk, source, now)
    fresh = update_candles(desk, source, now, lambda: time.monotonic() - began > BUDGET, desk.settings(now)["coins"])
    spot.update(desk, source, now, lambda: time.monotonic() - began > BUDGET)
    ideas.update(desk, source, now, lambda: time.monotonic() - began > BUDGET)
    score.update(desk, source, now, lambda: time.monotonic() - began > BUDGET)
    urges.update(desk, source, now, lambda: time.monotonic() - began > BUDGET)
    scene = real(recording, desk, now, approved)
    halt = {money: guard(scene, desk, money)[0] for money in ("paper", "real")}
    if halt != desk.get("halt"):
        desk.put("halt", halt)               # for fast.py, which knows no scene
    warn = desk.settings(now)["alert_warnings"] and not desk.get("set.demo", False)
    alerts = collect(scene, desk, phone, own_coin_alerts(desk, phone, source, now, lambda: time.monotonic() - began > BUDGET) if warn else ())
    problem = mail_out(desk, key, to, phone, now, send)
    if problem != desk.get("email_problem"):
        desk.put("email_problem", problem)
    return {"alerts": alerts, "fresh": fresh, "email_problem": problem}


def own_account(recording: Store, desk: Desk, phone: Phone, key: Any, now: int, transport: own.Send = own.send) -> Dict[str, Any]:
    """Read the owner's account once an hour. A key that has gained a dangerous right is dropped, and the owner is told."""
    if key is None or not own.due(desk, now):
        return {"drop_key": False, "alerts": []}
    try:
        code = own.update(recording, desk, key.token, now, transport)
    except Exception as e:                   # a surprise in the account must not stop the market alerts
        desk.log(now, "ALL", "ACCOUNT_FAILED", type(e).__name__)
        return {"drop_key": False, "alerts": []}
    if code != "KEY_CAN_TRADE":
        return {"drop_key": False, "alerts": []}
    title, body = phone.say("key_title"), phone.say("key")
    desk.raise_alert("key:%d" % now, now, title, body)
    return {"drop_key": True, "alerts": [{"key": "key:%d" % now, "title": title, "body": body, "quiet": False, "route": ""}]}


def pass_once(recording_path: str, desk_path: str, language: str, zone: str, key: str, to: str, account_key: Any = None) -> str:
    connection, recording, desk = Connection(), Store(recording_path), Desk(desk_path)
    try:
        chosen = desk.get("set.language", "auto")
        phone = Phone(language if chosen == "auto" else chosen, zone)
        mine = own_account(recording, desk, phone, account_key, int(time.time()))      # first, so that new trades get their warnings now
        found = look(recording, desk, CoinbasePublic(connection, attempts=2), phone, key, to)
        return json.dumps(dict(found, alerts=mine["alerts"] + found["alerts"], drop_key=mine["drop_key"]))
    finally:
        connection.close()
        recording.close()
        desk.close()


def test_email(language: str, key: str, to: str) -> str:
    """Send one test email now. Returns "" or a code that says what went wrong."""
    if not key_ok(key):
        return "BAD_KEY"
    if not address_ok(to):
        return "BAD_ADDRESS"
    phone = Phone(language)
    try:
        send_email(key, to, phone.say("test_title"), phone.say("test") + "\n\n" + phone.say("footer"), "test:%d" % time.time())
    except urllib.error.HTTPError as e:
        return "EMAIL_REFUSED_%d" % e.code
    except (OSError, http.client.HTTPException):
        return "EMAIL_NO_CONNECTION"
    return ""

