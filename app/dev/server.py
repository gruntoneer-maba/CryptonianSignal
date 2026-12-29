"""Run the screens in a desktop browser against the real Python engine, with an imaginary phone.

    npm run build && python dev/server.py          an empty phone
    npm run build && python dev/server.py --filled made-up prices stored where the recording would be

Nothing is contacted and everything is forgotten when it stops.
"""
from __future__ import annotations

import http.server
import json
import mimetypes
import sys
import tempfile
import time
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(APP.parent))

from cryptonian import account, app, bursts, buycheck, phone, score  # noqa: E402
from cryptonian.bars import DAY, HOUR, Bar  # noqa: E402
from cryptonian.desk import Desk  # noqa: E402
from cryptonian.store import Store  # noqa: E402

FOLDER = tempfile.TemporaryDirectory()
RECORDING, DESK = (str(Path(FOLDER.name) / n) for n in ("market.sqlite", "signals.sqlite"))
DEVICE = {"recording": True, "last": 0, "coins": 0, "days": 0, "stalled": False, "notifications": True, "background": True, "watchdog": "",
          "mailTo": "", "mailKey": False, "coinbaseKey": False, "version": "development", "build": 0, "language": "en"}
FILE = {}


def fill() -> None:
    from cryptonian.contracts import CONTRACTS
    from cryptonian.rehearsal import made_up_prices
    from tests.test_app import quote
    recording, desk, now = Store(RECORDING), Desk(DESK), int(time.time())
    end = now // HOUR * HOUR
    for i, (coin, bars) in enumerate(made_up_prices(tuple(CONTRACTS), 41, 2, start=end - 41 * 24 * HOUR).items()):
        desk.save_candles(CONTRACTS[coin].product_id, bars, now)
        for h in range(5 * 24, -1, -1):
            wave = ((h * 7 + i * 5) % 23 - 9) / 1e6
            recording.save_snapshot(quote(coin, now - 60 - h * HOUR, bars[-1 - h].close, funding_rate=wave, open_interest=1_000.0 + 3 * h, index_price=bars[-1 - h].close * (1 - 20 * wave)))
    names = (("SOL", "Solana"), ("DOGE", "Dogecoin"), ("PEPE", "Pepe"), ("LINK", "Chainlink"), ("WIF", "dogwifhat"), ("ONDO", "Ondo"), ("AERO", "Aerodrome Finance"), ("RSR", "Reserve Rights"))
    desk.put("spot.list", {"ts": now - 900, "coins": [{"coin": c, "name": n, "price": 10 ** (2 - i), "day_usd": 9e6 / (i + 1), "change": (i * 5 % 7 - 3) / 50, "since": 0,
                                                       "limit_only": False, "joined": now - 3 * HOUR if c == "AERO" else 0} for i, (c, n) in enumerate(names)],
                           "risen": [{"coin": c, "change": x, "day_usd": u} for c, x, u in (("AERO", 1.31, 1.4e6), ("TINY", 0.27, 61_000), ("ONDO", 0.19, 1.5e6), ("LINK", 0.11, 2.2e6), ("SOL", 0.07, 9e6))]})
    thin = [("TINY", "Tiny Coin", 0.0041, 61_000, 0.27)] + [("Q%d" % i, "Quiet coin %d" % i, 0.5 + i, 60_000 - 400 * i, (i % 9 - 4) / 100) for i in range(140)]
    desk.put("spot.all", {"ts": now - 900, "coins": [[c["coin"], c["name"], c["price"], c["day_usd"], c["change"], 0, False] for c in desk.get("spot.list")["coins"]]
                          + [[c, n, p, u, x, 0, False] for c, n, p, u, x in thin]})
    desk.put("spot.ends", {"ts": now, "coins": {"AERO": {"at": now + 11 * DAY, "link": "https://status.exchange.coinbase.com"}, "SOL": {"at": None, "link": None}}})
    desk.put("spot.near", {"LINK": {"ts": now - 4 * HOUR, "rise": 0.063, "usd": 31_000, "need": 76_000}})
    desk.put("spot.costs", {c: {"ts": now, "share": 0.0004 * 2 ** i} for i, (c, _) in enumerate(names[:-1])})
    for ago, coin, up in ((9 * DAY, "WIF", 0.064), (2 * HOUR, "ONDO", 0.052), (120, "PEPE", 0.071)):
        desk.save_spike(coin, now - ago, {"price": 1.07, "before": 1.07 / (1 + up), "rise": up, "usd": 240_000, "day_usd": 5e6, "times": 14.2, "cost": 0.003, "at": now - ago, "after_gap": False})
    score.FROM = now - 8 * DAY          # so that the scorecard has something to show
    for ago, coin, up, hour, day in ((7 * DAY, "AERO", 0.081, 1.12, 0.97), (6 * DAY, "RSR", 0.055, 0.96, 0.91), (5 * DAY, "SOL", 0.052, None, None), (20 * HOUR, "TINY", 0.12, 0.88, None)):
        i = desk.save_spike(coin, now - ago, {"price": 1.0, "before": 1 / (1 + up), "rise": up, "usd": 90_000, "day_usd": 2e6, "times": 11.0, "cost": 0.004, "at": now - ago, "after_gap": False})
        desk.score_spike(i, {"buy": 1.0, **({"hour": hour} if hour else {}), **({"day": day} if day else {})})
    for ago, coin, times, change, hour, day in ((300, "WIF", 62, -0.031, None, None), (3 * HOUR, "PEPE", 118, 0.044, 1.02, None), (4 * DAY, "RSR", 53, 0.002, 0.97, 0.93), (5 * DAY, "AERO", 71, -0.06, 1.05, 1.11)):
        i = desk.save_spike(coin, now - ago, {"price": 1.0, "before": 1 / (1 + change), "change": change, "usd": 4_000 * times, "day_usd": 2e6, "times": times, "cost": 0.004, "at": now - ago}, "bursts")
        desk.score_spike(i, {"buy": 1.0, **({"hour": hour} if hour else {}), **({"day": day} if day else {})}, "bursts")
    for ago, coin, mood, prices in ((7.8 * DAY, "WIF", "fomo", (1.03, 0.91, 0.84)), (7.6 * DAY, "AERO", "bored", (0.99, 1.18, 1.31)), (7.5 * DAY, "RSR", None, (0.98, 0.95, 0.97)), (3 * DAY, "TINY", "fomo", (1.06, 0.7)),
                                    (2 * DAY, "SOL", "calm", None), (2 * HOUR, "RSR", "unsure", (0.985,))):
        desk.save_urge(None, coin, int(now - ago), dict({"mood": mood, "cost": 0.003}, **({"buy": 1.0, **dict(zip(("hour", "day", "week"), prices))} if prices else {})))
    desk.put("fast", {"since": now - 2 * DAY, "last": now, "gaps": [[now - 5 * HOUR, 140]], "coins": 8})
    start = now - 6 * DAY
    desk.put("ideas.paper", {c: {"group": g, "at": start, "start": 1.0, "btc": 100.0, "price": 1 + (i * 7 % 9 - 4) / 25, "book": 0.001 * (i + 1), "ts": now - 600}
                             for i, (c, g) in enumerate([(c, "picks") for c in ("STRK", "ALGO", "ENA", "VVV", "HYPE")] + [(c, "new") for c in ("GEOD", "PEARL", "CT", "ARX")])})
    desk.put("ideas.btc", {"price": 102.0, "book": 0.0001, "ts": now - 600})
    desk.put("ideas.line", [[start + h * HOUR, ((h * 5) % 17 - 8) / 300 + h / 4000 - 0.01, ((h * 3) % 13 - 6) / 600 + h / 9000 - 0.01] for h in range(0, 145, 3)])
    desk.put("eurusd", {"rate": 1.25, "ts": now})
    DEVICE.update(last=now - 60, coins=len(CONTRACTS), days=5)


class Handler(http.server.BaseHTTPRequestHandler):
    def reply(self, status: int, kind: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        path = (APP / "dist" / (self.path.split("?")[0].lstrip("/") or "index.html")).resolve()
        if not path.is_file() or (APP / "dist") not in path.parents:
            return self.reply(404, "text/plain", b"not found")
        self.reply(200, mimetypes.guess_type(path)[0] or "application/octet-stream", path.read_bytes())

    def do_POST(self) -> None:
        a = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "{}")
        answer = getattr(self, "on_" + self.path.rsplit("/", 1)[1], lambda a: {})(a)
        self.reply(200, "application/json", json.dumps(answer).encode())

    def log_message(self, *a: object) -> None: ...

    def on_call(self, a):
        return {"json": app.call(RECORDING, DESK, a["view"], a["args"])}

    def on_device(self, a):
        return DEVICE

    def on_setRecording(self, a):
        DEVICE["recording"] = a["on"]
        return {}

    def on_askNotifications(self, a):
        DEVICE["notifications"] = True
        return {}

    def on_askBackground(self, a):
        DEVICE["background"] = True
        return {}

    def on_setWatchdog(self, a):
        ok = not a["url"] or phone.watchdog_ok(a["url"])
        DEVICE["watchdog"] = a["url"] if ok else DEVICE["watchdog"]
        return {"ok": ok}

    def on_setMail(self, a):
        DEVICE.update(mailTo=a["to"], mailKey=bool(a["key"]) if "key" in a else DEVICE["mailKey"])
        return {}

    def on_testMail(self, a):
        return {"code": "EMAIL_NO_CONNECTION"}

    def on_connectAccount(self, a):
        """No key is needed here. The account is the made-up one from the tests; "trade", "hidden" or "bad" shows what goes wrong."""
        from tests.test_account import BTC, ETH, Bank, coin, http
        type(self).bank = bank = Bank()
        now = int(time.time())
        for days, product, side, size, price in ((9, BTC, "BUY", 1, 98.0), (8, BTC, "SELL", 1, 101.5), (5, ETH, "SELL", 2, 103.0), (4, ETH, "BUY", 2, 104.0), (1, BTC, "BUY", 1, 100.0)):
            bank.trade(product, now - days * DAY, side, size, price)
        bank.hold(BTC, "LONG", 1)
        bank.accounts += [coin("SOL", "3.25"), coin("PEPE", "1250000.5"), coin("XRP", "0.00004217"), coin("ODDCOIN", "12")]
        bank.prices.update({"BTC-USD": "61234.5", "SOL-USD": "142.31", "PEPE-USD": "0.00000912", "XRP-USD": "1.914"})
        if "bad" in a["text"]:
            return {"code": "KEY_NOT_FOUND"}
        if "trade" in a["text"]:
            return {"code": "KEY_CAN_TRADE"}
        if "hidden" in a["text"]:
            bank.fail = {"cfm/balance_summary": http(403), "cfm/positions": http(403)}
            bank.proof_before = now - 80 * DAY
        DEVICE["coinbaseKey"] = True
        return self.on_refreshAccount(a)

    def on_refreshAccount(self, a):
        return {"code": account.update(Store(RECORDING), Desk(DESK), lambda path: "signed:" + path, int(time.time()), self.bank)}

    def on_checkCoin(self, a):
        """An imaginary order book and month. TINY has hardly any buyers and has already risen a lot."""
        coin, now, hour = a["coin"], int(time.time()), int(time.time()) // HOUR * HOUR
        price = next(c[2] for c in Desk(DESK).get("spot.all")["coins"] if c[0] == coin)
        quiet = coin == "TINY" or coin.startswith("Q")
        gap, size = (0.012, 90) if quiet else (0.0006, 9_000)
        book = [[(price * (1 + side * gap * (0.5 + i / 3)), size / price) for i in range(25)] for side in (-1, 1)]
        bars = [Bar(hour - (720 - i) * HOUR, p, p * 1.021, p * 0.982, p, 2_000 / p if quiet else 90_000 / p) for i in range(720) for p in (price * (1.1 - (0.5 if quiet else 0.12) * abs(i - 300) / 420 if i < 700 else 0.93),)]
        desk = Desk(DESK)
        desk.put("check", {"coin": coin, "ts": now, "price": price, "bids": book[0], "asks": book[1], "past": buycheck.past(bars, price, now)})
        time.sleep(0.5)
        return {"code": ""}

    def on_readVolumes(self, a):
        desk, end = Desk(DESK), (int(time.time()) - 5) // 60 * 60
        time.sleep(1.5)
        coins = desk.get("spot.list")["coins"]
        desk.put("bursts", {"ts": end, "missed": 1, "rows": sorted(({"coin": c["coin"], "name": c["name"], "times": t, "usd": c["day_usd"] / 288 * t, "price": c["price"], "before": c["price"] / (1 + x), "change": x}
                                                                  for c, t, x in zip(coins, (12.4, 0.8, 31.0, 1.1, 64.2, 0.4, 14.0, 0.02), (0.012, -0.002, -0.041, 0.0, 0.027, 0.001, -0.004, 0.0))), key=lambda r: -r["times"])})
        return {"code": ""}

    def on_disconnectAccount(self, a):
        DEVICE["coinbaseKey"] = False
        account.disconnect(DESK)
        return {}

    def on_saveRecording(self, a):
        return {"saved": True}

    def on_saveFile(self, a):
        FILE.update(a)
        return {"saved": True}

    def on_weeklyOn(self, a):
        DEVICE["weekly"] = {"name": "Documents", "last": int(time.time() * 1000)}
        return {"chosen": True, "code": ""}

    def on_weeklyNow(self, a):
        """The second backup finds the folder gone."""
        DEVICE["weekly"]["problem"] = "BACKUP_FOLDER_LOST"
        return {"code": "BACKUP_FOLDER_LOST"}

    def on_weeklyOff(self, a):
        DEVICE["weekly"] = None
        return {}

    def on_openFile(self, a):
        return {"data": FILE["data"]} if FILE else {}


if __name__ == "__main__":
    if "--filled" in sys.argv:
        fill()
    if "--unready" in sys.argv:
        DEVICE.update(recording=False, notifications=False, background=False)
    port = next((int(x) for x in sys.argv[1:] if x.isdigit()), 8765)
    print("http://127.0.0.1:%d" % port, flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()
