"""Watches spot prices as they happen and tells the owner about spikes, about unusually large trading, and about the coins they bought.

It runs beside the recording for as long as the app allows, on a stream that Coinbase sends every five seconds for each
coin that moved. An alert is news, not a signal: see spikes.py and bursts.py. Nothing here can place an order.
"""
from __future__ import annotations

import json
import time
from collections import deque
from contextlib import contextmanager
from typing import Any, Callable, ContextManager, Deque, Dict, Iterator, List, Optional, Tuple

from . import desk as d
from . import bursts, euro, spot, stops
from .bars import DAY
from .coinbase import CoinbasePublic, DataError, seconds
from .desk import Desk
from .phone import Connection
from .spikes import EXITS, MINUTE, RULES, after_costs, book_cost, break_even, earlier, is_spike, leave, usual
from .watch import Phone, quiet_now

URL = "wss://advanced-trade-ws.coinbase.com"
SILENT = 20            # without any price for this long, the connection is dead
GAP = 15               # a longer break is a gap: the price may have moved unseen
AGAIN = 10             # ask about the same coin's volume no sooner than this
NEARLY = 0.8           # the stream only estimates the volume of five minutes, so the candles are asked from this share on
SAME_NEWS = 600        # a spike and its volume are one piece of news
FLAT = 0.005           # a smaller price change counts as none
LOOK_BACK = 60 * MINUTE  # far enough to find the last trade before the window in a quiet coin
EVERY, SAVE_EVERY = 5, 30
USUAL_SIZE = 250.0


class Out:
    """What the phone does for the watcher. FastWatch.java has the same methods."""

    def go(self) -> bool: ...                                     # may it go on?
    def online(self) -> bool: ...
    def metered(self) -> bool: ...                                # mobile data?
    def hold(self, on: bool) -> None: ...                         # keep the processor awake, or let it sleep
    def asleep(self) -> int: ...                                  # 0: screen on, 1: screen off, 2: deep sleep
    def alert(self, key: str, title: str, body: str, quiet: bool, route: str) -> None: ...


class Watcher:
    def __init__(self, desk: Desk, source: CoinbasePublic, phone: Phone, out: Any, clock: Callable[[], float] = time.time):
        self.desk, self.source, self.phone, self.out, self.clock = desk, source, phone, out, clock
        self.prices: Dict[str, Deque[Tuple[float, float]]] = {}
        self.volume: Dict[str, float] = {}             # coins traded in 24 hours
        self.hold: Dict[str, float] = {}
        self.told = {s["coin"]: s["ts"] for s in reversed(desk.spikes(int(clock()) - DAY, 500))}
        self.flow: Dict[str, Deque[Tuple[float, float]]] = {}      # how much each message added to that
        self.burst_hold: Dict[str, float] = {}
        self.burst_told = {s["coin"]: s["ts"] for s in reversed(desk.spikes(int(clock()) - DAY, 500, "bursts"))}
        self.highs: Dict[int, float] = {}
        self.lags: Deque[float] = deque(maxlen=300)    # phone's clock minus Coinbase's, for the newest messages
        self.unbroken = clock()                        # no gap in the prices since then
        self.last: Optional[float] = None              # Coinbase's time of the newest message
        self.tended = self.saved = 0.0
        self.stats: Dict[str, Any] = desk.get("fast") or {"since": clock(), "last": None, "gaps": [], "coins": 0}
        self.reload()

    # What to watch -------------------------------------------------------------------------------
    def reload(self) -> None:
        now = self.clock()
        self.settings = self.desk.settings(int(now))
        self.rules = RULES._replace(rise=self.settings["spike_rise"])
        self.quiet = quiet_now(self.settings["quiet"], self.phone, int(now))
        self.practice = self.desk.get("fast.practice")
        self.trades = [e for e in d.open_trades(self.desk) if d.is_spot(e)]
        self.stops = {c: x for c, x in stops.known(self.desk, int(now)).items() if not x["hit"] and self.settings["alert_warnings"]}
        self.coins = {c["coin"]: c for c in (self.desk.get("spot.list") or {"coins": []})["coins"] if spot.tradable(self.desk, c["coin"])}
        self.tended = now

    def wanted(self) -> Optional[List[str]]:
        """The coins to follow now, or None if the owner has switched this off."""
        if not d.follows_live(self.settings):
            return None
        practising = self.practice and self.practice.get("delay") is None
        if self.settings["spike_wifi"] and self.out.metered() or self.quiet and not self.trades and not practising:
            return []
        return sorted(set(self.coins) | {e["coin"] for e in self.trades} | set(self.stops))

    def tend(self) -> bool:
        """The regular chores. True if they were due."""
        now = self.clock()
        if 0 <= now - self.tended < EVERY:
            return False
        self.reload()
        for e in self.trades:                          # an hour can end without a new price
            past = self.prices.get(e["coin"])
            if past:
                self.check_trade(e, past[-1][1], now)
        if not 0 <= now - self.saved < SAVE_EVERY:
            self.save()
        return True

    # Prices --------------------------------------------------------------------------------------
    def take(self, message: Dict[str, Any]) -> None:
        if message.get("type") == "error":
            raise OSError("Coinbase: %s" % message.get("message"))
        if message.get("channel") != "ticker_batch":
            return
        ts, now = seconds(message["timestamp"]), self.clock()
        self.arrived(ts, now)
        for event in message["events"]:
            for x in event["tickers"]:
                self.price(x["product_id"].rsplit("-", 1)[0], ts, float(x["price"]), float(x["volume_24_h"]))
        p = self.practice
        if p and p.get("delay") is None and ts + min(self.lags) >= p["at"]:
            self.practise(p)

    def arrived(self, ts: float, now: float) -> None:
        before = self.stats["last"] if self.last is None else self.last
        if self.stats.pop("paused", None) or before is None:
            self.unbroken = ts
        elif ts - before > GAP:
            self.unbroken = ts
            self.stats["gaps"] = (self.stats["gaps"] + [[before, ts - before]])[-200:]
        elif self.last is None:
            self.unbroken = ts
        self.last = self.stats["last"] = ts
        self.stats["lag"] = now - ts
        self.lags.append(now - ts)

    def price(self, coin: str, ts: float, price: float, volume: float) -> None:
        if not price > 0:
            return
        past = self.prices.setdefault(coin, deque())
        past.append((ts, price))
        while len(past) > 1 and past[1][0] <= ts - self.rules.window:
            past.popleft()
        flow, added = self.flow.setdefault(coin, deque()), volume - self.volume.get(coin, volume)
        if added > 0:                                  # it also falls, as the trades of yesterday drop out of the 24 hours
            flow.append((ts, added))
        while flow and flow[0][0] <= ts - bursts.WINDOW:
            flow.popleft()
        self.volume[coin] = volume
        for e in self.trades:
            if e["coin"] == coin:
                self.check_trade(e, price, ts)
        s = self.stops.get(coin)
        if s and price <= s["price"] and ts >= s["set"]:
            del self.stops[coin]
            if stops.hit(self.desk, coin, price, int(ts)):
                self.tell(stops.key(coin, s), self.phone.say("stop_title", coin=coin), self.phone.say("stop", price=euro.price(price, euro.rate(self.desk)), stop=euro.price(s["price"], euro.rate(self.desk))), "stops", self.quiet)
        if coin in self.coins:
            if self.settings["spikes"]:
                self.check_spike(coin, ts, price)
            self.check_burst(coin, ts, price)

    # Spikes --------------------------------------------------------------------------------------
    def check_spike(self, coin: str, ts: float, price: float) -> None:
        past = self.prices[coin]
        whole = ts - self.rules.window >= self.unbroken and earlier(past, ts, self.rules)
        if price / (whole or past[0][1]) - 1 < self.rules.rise - 1e-12 or ts < self.hold.get(coin, 0) or ts - self.told.get(coin, 0) < self.rules.quiet:
            return
        self.hold[coin] = ts + AGAIN
        try:
            bars = self.source.minutes(coin + "-USD", int(ts) - LOOK_BACK, int(ts) + MINUTE)
        except DataError as e:
            self.desk.log(int(ts), coin, "SPIKE_NOT_CHECKED", str(e))
            return
        before = whole or next((b.close for b in reversed(bars) if b.start + MINUTE <= ts - self.rules.window), None)      # after a gap, Coinbase knows better
        if not before:
            return
        inside = [b for b in bars if b.start >= ts // MINUTE * MINUTE - self.rules.window + MINUTE]
        amount, usd = sum(b.volume for b in inside), sum(b.volume * (b.low + b.high) / 2 for b in inside)
        day = max(0.0, self.volume[coin] - amount) * before
        risen = price / before - 1
        if not is_spike(risen, usd, day, ts - self.coins[coin]["since"], None, self.rules):
            self.missed(coin, ts, risen, usd, day)
            return
        self.told[coin] = ts
        cost = self.cost(coin)
        spike = {"price": price, "before": before, "rise": risen, "usd": usd, "day_usd": day, "times": usd / usual(day, self.rules), "cost": cost, "at": ts,
                 "after_gap": not whole}
        title, body = self.words(coin, spike)
        id = self.desk.save_spike(coin, int(ts), spike)
        self.tell("spike:%s:%d" % (coin, int(ts)), title, body, "spot/%s?spike=%d" % (coin, id), self.quiet, email=False)

    def missed(self, coin: str, ts: float, risen: float, usd: float, day: float) -> None:
        """Remember a quick rise on too little trading, so that the screen can say why there was no alert. The closest one of the day counts."""
        need = max(self.rules.least_usd, self.rules.times_usual * usual(day, self.rules))
        near = {k: v for k, v in self.desk.get("spot.near", {}).items() if ts - v["ts"] < DAY}
        if risen >= self.rules.rise - 1e-12 and usd < need and usd / need > (near[coin]["usd"] / near[coin]["need"] if coin in near else -1):
            near[coin] = {"ts": ts, "rise": risen, "usd": usd, "need": need}
            self.desk.put("spot.near", near)

    # Unusual volume ----------------------------------------------------------------------------------
    def check_burst(self, coin: str, ts: float, price: float) -> None:
        """Seen and kept whenever live prices are on. Told only if the owner wants these alerts."""
        times, amount = self.settings["volume_times"], sum(n for _, n in self.flow[coin])
        about = usual(max(0.0, self.volume[coin] - amount) * price)
        if amount * price < NEARLY * max(bursts.LEAST_USD, times * about) or ts < self.burst_hold.get(coin, 0) or ts - self.burst_told.get(coin, 0) < bursts.QUIET:
            return
        self.burst_hold[coin] = ts + AGAIN
        minute = int(ts) // MINUTE * MINUTE
        try:
            bars = self.source.minutes(coin + "-USD", minute - LOOK_BACK, minute + MINUTE)
        except DataError as e:
            self.desk.log(int(ts), coin, "VOLUME_NOT_CHECKED", str(e))
            return
        start = minute - bursts.WINDOW + MINUTE        # the minute that has just begun is the fifth
        before = next((b.close for b in reversed(bars) if b.start < start), price)
        day = max(0.0, self.volume[coin] - sum(b.volume for b in bars if b.start >= start)) * before
        if day < self.rules.least_day_usd or ts - self.coins[coin]["since"] < self.rules.least_age:
            return
        x = bursts.measure(bars, start, minute + MINUTE, day)
        if x["usd"] < bursts.LEAST_USD or x["times"] < times or not x["before"]:
            return
        self.burst_told[coin] = ts
        x.update(price=price, change=price / x["before"] - 1, day_usd=day, cost=self.cost(coin), at=ts)
        id, known = self.desk.save_spike(coin, int(ts), x, "bursts"), ts - self.told.get(coin, 0) < SAME_NEWS
        if self.settings["volume_alerts"] and not known:
            title, body = self.burst_words(coin, x)
            self.tell("volume:%s:%d" % (coin, int(ts)), title, body, "spot/%s?volume=%d" % (coin, id), self.quiet, email=False)

    def burst_words(self, coin: str, x: Dict[str, Any]) -> Tuple[str, str]:
        say, fx, last, change = self.phone.say, euro.rate(self.desk), spot.ends(self.desk).get(coin), x["change"]
        body = say("volume_flat" if abs(change) < FLAT else "volume_up" if change > 0 else "volume_down", usd=euro.short(x["usd"], fx), change="%.1f%%" % (100 * abs(change)), price=euro.price(x["price"], fx))
        if (self.desk.get("halt") or {}).get("real"):
            body += say("spike_halt")
        if last:
            body = (say("spike_ends_at", time=self.phone.time(last["at"])) if last["at"] else say("spike_ends")) + body
        return say("volume_title", coin=coin, times="%.0f" % x["times"]), body

    def cost(self, coin: str) -> Optional[float]:
        """What the order book takes from a small round trip now, or when it was last read."""
        try:
            return book_cost(*self.source.book(coin + "-USD"), usd=USUAL_SIZE)
        except DataError:
            return (self.desk.get("spot.costs", {}).get(coin) or {}).get("share")

    def words(self, coin: str, s: Dict[str, Any]) -> Tuple[str, str]:
        say, now, fx = self.phone.say, int(self.clock()), euro.rate(self.desk)
        body = say("spike", price=euro.price(s["price"], fx), usd=euro.short(s["usd"], fx), times="%.0f" % s["times"])
        if s["cost"] is not None:
            body += say("spike_costs", even="%.1f%%" % (100 * break_even(s["cost"], spot.fee(self.desk)["share"])))
        if (self.desk.get("halt") or {}).get("real"):
            return say("spike_title", coin=coin, rise="%.1f%%" % (100 * s["rise"])), body + say("spike_halt")
        last = spot.ends(self.desk).get(coin)
        if last:
            return say("spike_title", coin=coin, rise="%.1f%%" % (100 * s["rise"])), (say("spike_ends_at", time=self.phone.time(last["at"])) if last["at"] else say("spike_ends")) + body
        most = spot.most(self.desk, now, "real", s["cost"] or 0.0, self.settings["spike_exit"])
        if most is not None:
            body += say("spike_most", most=euro.whole(most, fx)) if most >= (fx or 1.0) else say("spike_none")
        return say("spike_title", coin=coin, rise="%.1f%%" % (100 * s["rise"])), body

    # Coins the owner bought ------------------------------------------------------------------------
    def check_trade(self, e: Dict[str, Any], price: float, ts: float) -> None:
        high = self.highs.get(e["id"]) or self.high_before(e, ts)
        if price > high:
            self.desk.put("spot.high.%d" % e["id"], price)
        self.highs[e["id"]] = high = max(high, price)
        reason = "STOP" if price <= e["stop"] else leave(EXITS[e["exit_rule"]], e["entry"], high, price, ts - e["opened"])
        if reason:
            left = after_costs(price / e["entry"] - 1, (self.desk.get("spot.costs", {}).get(e["coin"]) or {}).get("share") or 0.0, spot.fee(self.desk)["share"])
            self.tell("spot:%d:%s" % (e["id"], reason), self.phone.say("exit_" + reason, coin=e["coin"]),
                      self.phone.say("exit_body" if e["money"] == "real" else "exit_paper", price=euro.price(price, euro.rate(self.desk)), entry=euro.price(e["entry"], euro.rate(self.desk)), left="%+.1f%%" % (100 * left)),
                      "journal", False)                # quiet hours don't hold this back: the owner is in a trade that lasts an hour

    def high_before(self, e: Dict[str, Any], ts: float) -> float:
        known = self.desk.get("spot.high.%d" % e["id"]) or e["entry"]
        start = max(e["opened"] // MINUTE * MINUTE + MINUTE, int(ts) - 5 * 60 * MINUTE)      # the minute of the purchase may hold an earlier high
        if ts - start < MINUTE:
            return known
        try:
            return max([known] + [b.high for b in self.source.minutes(e["coin"] + "-USD", start, int(ts))])
        except DataError:
            return known

    # Telling ---------------------------------------------------------------------------------------
    def tell(self, key: str, title: str, body: str, route: str, quiet: bool, email: bool = True) -> None:
        if self.desk.raise_alert(key, int(self.clock()), title, body, email):
            self.out.alert(key, title, body, quiet, route)

    def practise(self, p: Dict[str, Any]) -> None:
        """Everything a real alert does, on the busiest coin, and how long that took from the planned moment."""
        coin, asleep = next(iter(self.coins), "BTC"), self.out.asleep()
        try:
            self.source.minutes(coin + "-USD", int(self.clock()) - LOOK_BACK, int(self.clock()))
        except DataError:
            pass
        self.cost(coin)
        self.out.alert("practice", self.phone.say("practice_title"), self.phone.say("practice"), False, "spikes")
        self.practice = dict(p, delay=max(0.0, self.clock() - p["at"]), asleep=asleep)
        self.desk.put("fast.practice", self.practice)

    # How well it works -----------------------------------------------------------------------------
    def save(self) -> None:
        now = self.clock()
        self.stats.update(gaps=[g for g in self.stats["gaps"] if g[0] + g[1] > now - DAY], coins=len(self.prices))
        self.desk.put("fast", self.stats)
        self.saved = now

    def pause(self) -> None:
        if not self.stats.get("paused"):
            self.stats["paused"] = True
            self.last = None
            self.save()


# The connection --------------------------------------------------------------------------------------
Stream = Iterator[Optional[Dict[str, Any]]]


@contextmanager
def connect(coins: List[str]) -> Iterator[Stream]:
    from websockets.exceptions import WebSocketException       # here, because only this function needs the library
    from websockets.sync.client import connect as open_socket
    try:
        with open_socket(URL, user_agent_header="research-client", open_timeout=10, close_timeout=2, max_size=4 << 20) as ws:
            ws.send(json.dumps({"type": "subscribe", "channel": "ticker_batch", "product_ids": [c + "-USD" for c in coins]}))
            yield _messages(ws)
    except WebSocketException as e:
        raise OSError("stream closed: %r" % e) from e


def _messages(ws: Any) -> Stream:
    heard = time.monotonic()
    while True:
        try:
            text = ws.recv(timeout=EVERY)
        except TimeoutError:
            if time.monotonic() - heard >= SILENT:
                raise OSError("no prices for %d seconds" % SILENT) from None
            yield None
            continue
        heard = time.monotonic()
        yield json.loads(text)


def follow(w: Watcher, open_stream: Callable[[List[str]], ContextManager[Stream]] = connect, sleep: Callable[[float], None] = time.sleep) -> None:
    """Until the owner switches it off or the app must stop. A lost connection is opened again within seconds."""
    failures = 0
    while w.out.go():
        w.reload()
        coins = w.wanted()
        if coins is None:
            w.desk.put("fast", None)
            w.desk.put("fast.practice", None)
            return
        if not coins or not w.out.online():
            if not coins:
                w.pause()
            w.out.hold(False)
            sleep(EVERY)
            continue
        w.out.hold(True)
        try:
            with open_stream(coins) as stream:
                for message in stream:
                    if message:
                        w.take(message)
                        failures = 0
                    if w.tend():
                        if not w.out.go() or w.wanted() != coins:
                            break
                        w.out.hold(True)
        except (OSError, ValueError, KeyError, TypeError) as e:
            failures += 1
            if failures == 3:                          # one lost connection is normal
                w.desk.log(int(w.clock()), "SPOT", "STREAM_FAILED", repr(e)[:300])
            sleep(min(2 ** failures, 15))
    w.save()


def watch(desk_path: str, language: str, zone: str, out: Any) -> None:
    """What the app calls, on a thread of its own."""
    connection, desk = Connection(timeout=5), Desk(desk_path)
    try:
        chosen, source = desk.get("set.language", "auto"), CoinbasePublic(connection, attempts=1)
        if desk.get("spot.list") is None and d.follows_live(desk.settings(int(time.time()))):
            spot.update_list(desk, source, int(time.time()))
        follow(Watcher(desk, source, Phone(language if chosen == "auto" else chosen, zone), out))
    finally:
        connection.close()
        desk.close()
