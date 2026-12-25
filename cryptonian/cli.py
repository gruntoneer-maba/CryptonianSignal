"""Command line. Reads public data and calculates. It has no way to place an order."""
from __future__ import annotations

import argparse
import hashlib
import statistics
import sys
import time
from typing import List, Optional

from .backtest import run
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic
from .config import build_market, costs_for, load, margin_for
from .contracts import CONTRACTS, SPOT_PROXY
from .health import check_series
from .proxy import compare
from .recorder import Recorder, status
from .bars import resample
from .risk import RiskLimits, size_position
from .store import Store
from .indicators import atr
from .strategy import Context, Decision, stand_aside

NATIVE_START = 1_752_710_400   # 2025-07-17, just before the contracts' first candle
PROXY_START = {"BTC": 1_451_606_400, "ETH": 1_463_529_600}  # 2016-01-01 and 2016-05-18


class CoinFlip:
    """Not a strategy. Random trades should lose roughly their costs; anything else is a bug."""

    name, timeframe, lookback = "plumbing-coin-flip", 4 * HOUR, 20

    def __init__(self, seed: int):
        self.seed, self.params = seed, {"seed": seed}

    def decide(self, ctx: Context) -> Decision:
        h = hashlib.sha256(("%d %s %d" % (self.seed, ctx.underlying, ctx.now)).encode()).digest()
        if ctx.position:
            return Decision("EXIT", None, None, "coin flip", "") if h[0] < 32 else stand_aside("coin flip")
        if len(ctx.bars) < self.lookback or h[0] >= 64:
            return stand_aside("coin flip")
        side, last = (1 if h[1] < 128 else -1), ctx.bars[-1].close
        return Decision("LONG" if side > 0 else "SHORT", last - side * 3 * atr(ctx.bars), None, "coin flip",
                        "it is random")


def cmd_fetch(a) -> int:
    store, source, now = Store(a.db), CoinbasePublic(), int(time.time())
    jobs = [(CONTRACTS[u].product_id, NATIVE_START) for u in CONTRACTS] + [(SPOT_PROXY[u], PROXY_START[u]) for u in CONTRACTS]
    for product, first in jobs:
        last = store.last_candle(product)
        start = first // HOUR * HOUR if last is None else last - 48 * HOUR
        added = store.save_candles(product, source.candles(product, start, now), now)
        print("%s: %d new candles, %d stored" % (product, added, len(store.candles(product))), flush=True)
    return 0


def cmd_record(a) -> int:
    print("recording to %s, stop with Ctrl+C" % a.db, flush=True)
    try:
        Recorder(CoinbasePublic(), Store(a.db)).run()
    except KeyboardInterrupt:
        pass
    return 0


def cmd_status(a) -> int:
    ok, text = status(Store(a.db), time.time())
    print(text)
    return 0 if ok else 1


def cmd_health(a) -> int:
    store = Store(a.db)
    for u, spec in CONTRACTS.items():
        spot = store.candles(SPOT_PROXY[u])
        for product, bars, closures, ref in ((spec.product_id, store.candles(spec.product_id), True, spot),
                                             (SPOT_PROXY[u], spot, False, None)):
            issues = check_series(bars, HOUR, closures, ref)
            print("\n%s: %d candles" % (product, len(bars)))
            for code in sorted({i.code for i in issues}):
                found = [i for i in issues if i.code == code]
                hours = sum(i.end - i.start for i in found) // HOUR
                print("  %-20s %5d times, %6d hours, %s" % (code, len(found), hours, "BLOCKS SIGNALS" if found[0].blocking else "information"))
                for i in sorted(found, key=lambda i: i.start - i.end)[:a.show if found[0].blocking else 0]:
                    print("      %s for %d h: %s" % (_utc(i.start), (i.end - i.start) // HOUR, i.detail))
    return 0


def cmd_proxy(a) -> int:
    store = Store(a.db)
    for u, spec in CONTRACTS.items():
        native, spot = store.candles(spec.product_id), store.candles(SPOT_PROXY[u])
        for step in (HOUR, 4 * HOUR, DAY):
            now = int(time.time())
            r = compare(resample(native, step, now), resample(spot, step, now), step)
            print("\n%s against its proxy %s, %d-hour candles" % (spec.product_id, SPOT_PROXY[u], step // HOUR))
            for k, v in r.items():
                print("  %-28s %.4f" % (k, v))
    return 0


def cmd_size(a) -> int:
    cfg, spec = load(a.config), CONTRACTS[a.contract]
    side = 1 if a.direction == "long" else -1
    equity = a.equity_eur * a.eurusd
    costs, margin = costs_for(a.contract, cfg), margin_for(a.contract, cfg)
    r = size_position(spec, side, costs.fill(spec, side, a.entry), a.stop, equity, [], costs, margin, RiskLimits(risk_per_trade=a.risk))
    print("%s %s, entry %s, stop %s" % (spec.product_id, a.direction.upper(), a.entry, a.stop))
    print("Costs and margin are ASSUMED unless you set your own in config.local.json.")
    if r.blocks:
        print("BLOCKED: " + ", ".join(r.blocks))
        return 1
    eur = lambda usd: "EUR %.2f" % (usd / a.eurusd)
    print("Contracts            %d" % r.contracts)
    print("Loss if stopped      %s, costs included (a gap can make it larger)" % eur(r.loss_if_stopped))
    print("Notional             %s" % eur(r.notional))
    print("Effective leverage   %.2fx" % r.effective_leverage)
    print("Margin needed        %s" % eur(r.margin_needed))
    print("Liquidation          %s" % ("%.2f" % r.liquidation if r.liquidation else "no price reaches it at this size"))
    return 0


def cmd_smoke(a) -> int:
    """Random trades through the whole engine, to check the accounts. Says nothing about any strategy."""
    m = build_market(Store(a.db), a.contract, a.data, load(a.config))
    print("PLUMBING TEST, not a strategy result. Data: %s, %d candles" % (m.label, len(m.bars)))
    gross, cost, trades, worst = [], [], 0, 0.0
    for seed in range(a.seeds):
        r = run([(m, CoinFlip(seed))], a.equity)
        gap = abs(r.equity[-1][1] - a.equity - sum(t.net for t in r.trades))
        worst = max(worst, gap)
        trades += len(r.trades)
        gross += [t.gross / (t.contracts * m.spec.notional(t.entry)) * 10_000 for t in r.trades]
        cost += [(t.fees - t.funding) / (t.contracts * m.spec.notional(t.entry)) * 10_000 for t in r.trades]
        if r.liquidations:
            print("  seed %d: %d LIQUIDATIONS" % (seed, r.liquidations))
        if r.halted:
            print("  seed %d: stopped by the 10%% drawdown limit on %s after %d trades" % (seed, _utc(r.halted), len(r.trades)))
    print("  %d random trades over %d runs" % (trades, a.seeds))
    if len(gross) > 1:
        error = statistics.stdev(gross) / len(gross) ** 0.5
        print("  average before fees and funding: %.1f bps, give or take %.1f" % (statistics.fmean(gross), 2 * error))
        print("  average fees and funding: %.1f bps" % statistics.fmean(cost))
    ok = worst < 1e-6 * a.equity
    print("  accounts reconcile to within $%.8f" % worst if ok else "  ACCOUNTS DO NOT RECONCILE: off by $%.6f" % worst)
    return 0 if ok else 1


def _utc(ts: int) -> str:
    return time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(ts))


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(prog="cryptonian", description=__doc__)
    p.add_argument("--db", default="data/market.sqlite")
    p.add_argument("--config", default="config.local.json")
    sub = p.add_subparsers(dest="cmd", required=True)
    for name, fn, text in (("fetch", cmd_fetch, "download candle history"),
                           ("record", cmd_record, "record funding, open interest, spread and depth every minute"),
                           ("status", cmd_status, "is the recorder alive? exits with 1 if not"),
                           ("health", cmd_health, "report gaps and bad data"),
                           ("proxy", cmd_proxy, "measure how far spot differs from the futures"),
                           ("size", cmd_size, "work out a position size, or why there is none"),
                           ("smoke", cmd_smoke, "run random trades to check the engine's accounts")):
        s = sub.add_parser(name, help=text)
        s.set_defaults(fn=fn)
        if name == "health":
            s.add_argument("--show", type=int, default=3)
        if name in ("size", "smoke"):
            s.add_argument("--contract", choices=sorted(CONTRACTS), required=True)
        if name == "size":
            s.add_argument("--direction", choices=("long", "short"), required=True)
            for f in ("--entry", "--stop", "--equity-eur", "--eurusd"):
                s.add_argument(f, type=float, required=True)
            s.add_argument("--risk", type=float, default=RiskLimits().risk_per_trade)
        if name == "smoke":
            s.add_argument("--data", choices=("NATIVE", "PROXY"), required=True)
            s.add_argument("--equity", type=float, default=50_000.0)
            s.add_argument("--seeds", type=int, default=20)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
