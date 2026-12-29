"""Command line. Reads public data and calculates. It has no way to place an order."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sqlite3
import statistics
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

from .backtest import run
from .bars import DAY, HOUR
from .coinbase import CoinbasePublic, DataError
from .config import build_market, calibrate, costs_for, load, margin_for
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
PROXY_START = 1_451_606_400    # 2016-01-01; coins listed later simply start later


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
    jobs = []
    for u in a.coins or CONTRACTS:
        for product, first in ((CONTRACTS[u].product_id, NATIVE_START), (SPOT_PROXY[u], PROXY_START)):
            first = first // HOUR * HOUR
            complete = store.fetched_since(product) is not None and store.last_candle(product) is not None
            jobs.append((product, first, store.last_candle(product) - 48 * HOUR if complete else first))
    failed = 0
    with ThreadPoolExecutor(4) as pool:  # download side by side, save one at a time
        waiting = {pool.submit(source.candles, product, start, now): (product, first) for product, first, start in jobs}
        for done in as_completed(waiting):
            product, first = waiting[done]
            try:
                print("%s: %d new candles" % (product, store.save_candles(product, done.result(), now)), flush=True)
                store.mark_fetched(product, first)
            except DataError as e:
                failed += 1
                print("%s: FAILED, %s" % (product, e), flush=True)
    return 1 if failed else 0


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


def cmd_import(a) -> int:
    """Take in the file that the phone recorder saves."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            path = Path(a.file)
            if path.read_bytes()[:2] == b"\x1f\x8b":
                plain = Path(folder) / "recording.sqlite"
                with gzip.open(path) as packed, open(plain, "wb") as out:
                    shutil.copyfileobj(packed, out)
                path = plain
            store = Store(a.db)
            print("%d new quotes" % store.merge(str(path)))
    except (OSError, EOFError, zlib.error, sqlite3.Error) as e:
        print("NOT IMPORTED: %s is not a readable recording (%s)" % (a.file, e))
        return 1
    for u, spec in CONTRACTS.items():
        print("%-5s %3d complete days" % (u, store.quote_days(spec.product_id)))
    return 0


def cmd_health(a) -> int:
    store = Store(a.db)
    for u, spec in CONTRACTS.items():
        try:
            m = build_market(store, u, "NATIVE", load(a.config))
        except ValueError:
            continue
        for product, bars, closures, ref in ((spec.product_id, m.bars, True, m.reference),
                                             (SPOT_PROXY[u], m.reference, False, None)):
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
        try:
            m = build_market(store, u, "NATIVE", load(a.config))
        except ValueError:
            continue
        native, spot = m.bars, m.reference
        if not spot:
            continue
        for step in (HOUR, 4 * HOUR, DAY):
            now = int(time.time())
            r = compare(resample(native, step, now), resample(spot, step, now), step)
            print("\n%s against its proxy %s, %d-hour candles" % (spec.product_id, SPOT_PROXY[u], step // HOUR))
            for k, v in r.items():
                print("  %-28s %.4f" % (k, v))
    return 0


def cmd_universe(a) -> int:
    from .universe import LIMITS, measure, verdict
    store, cfg = Store(a.db), load(a.config)
    print("Checks: " + ", ".join("%s %s" % kv for kv in LIMITS.items()))
    print("%-5s %9s %8s %7s %9s %9s %6s %9s %9s  %s" % (
        "coin", "value $", "fees $", "spread", "depth $k", "vol $M/d", "cost", "min 4h", "min 1h", "verdict"))
    show = lambda v, f: f % v if v is not None else "-"
    for u in CONTRACTS:
        s = measure(store, u, cfg)
        if s is None:
            print("%-5s no data" % u)
            continue
        failed, shorts = verdict(s)
        print("%-5s %9.2f %8.2f %7s %9s %9s %6s %9s %9s  %s" % (
            u, s.contract_value, s.round_trip_fee, show(s.spread_bps, "%.1f"),
            show(s.depth_usd and s.depth_usd / 1e3, "%.0f"), show(s.daily_volume_usd and s.daily_volume_usd / 1e6, "%.1f"),
            show(s.cost_share_of_risk and 100 * s.cost_share_of_risk, "%.0f%%"),
            show(s.minimum_equity_4h and s.minimum_equity_4h / a.eurusd, "%.0f"),
            show(s.minimum_equity_1h and s.minimum_equity_1h / a.eurusd, "%.0f"),
            "FAIL " + " ".join(failed) if failed else "pass" + ("" if shorts else ", longs only")))
    print("fees: both sides, at the assumed fee. cost: all costs of a round trip as a share of a 4h stop's loss.")
    print("min 4h, min 1h: smallest account in EUR that may hold one contract at 0.25% risk and 0.33x leverage.")
    return 0


def cmd_calibrate(a) -> int:
    found, path = calibrate(Store(a.db)), Path(a.config)
    mine = json.loads(path.read_text()) if path.exists() else {}
    for u, values in found.items():
        mine.setdefault(u, {}).update(values)
        print("%s: %s" % (u, values))
    if found:
        path.write_text(json.dumps(mine, indent=2) + "\n")
    print("%d coins had enough recorded data" % len(found))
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


def cmd_rehearse(a) -> int:
    """All Phase 2 settings on made-up prices: do they run, and do they trade often enough?"""
    from .rehearsal import ENOUGH, rehearse
    from .strategies import GRIDS
    rows = rehearse([a.only] if a.only else sorted(GRIDS), a.days, range(1, a.seeds + 1), a.workers)
    print("MADE-UP PRICES without any edge, BTC and ETH only. This says nothing about real profits.")
    print("enough: runs with at least %d trades and %d in each direction, as the approved rules need" % ENOUGH)
    print("%-11s %3s %-26s %7s %7s %7s %7s %8s %8s" % ("strategy", "h", "settings", "trades", "longs", "shorts", "enough", "before", "after"))
    for r in rows:
        n, p = r["runs"], dict(r["params"])
        hours = p.pop("timeframe") // HOUR
        print("%-11s %3d %-26s %7.0f %7.0f %7.0f %7s %+7.2fR %+7.2fR" % (
            r["name"], hours, " ".join("%s=%s" % kv for kv in p.items()), r["trades"] / n, r["longs"] / n, r["shorts"] / n,
            "%d/%d" % (r["enough"], n), r["gross_r"] / max(1, r["trades"]), r["net_r"] / max(1, r["trades"])))
    print("before and after: average result of a trade before and after fees and funding, in units of the planned loss.")
    liquidated = sum(r["liquidations"] for r in rows)
    print("%d simulated liquidations" % liquidated)
    return 1 if liquidated else 0


def _phase2_paths(a):
    home = Path(a.db).parent
    return {"coins": home / "coin_list.json", "log": home / "experiments.sqlite", "ledger": home / "holdout.json",
            "report": Path("reports") / "phase2.json"}


def cmd_freeze(a) -> int:
    from .evaluate import Locked, freeze_coins
    path = Path(a.config)
    try:
        frozen = freeze_coins(Store(a.db), _phase2_paths(a)["coins"], json.loads(path.read_text()) if path.exists() else {}, int(time.time()))
    except Locked as e:
        print("LOCKED: %s" % e)
        return 1
    print("frozen: " + ", ".join(c.name + ("" if c.shorts else " (longs only)") for c in frozen.coins))
    return 0


def cmd_evaluate(a) -> int:
    from . import evaluate as ev
    directions = {"both": (1, -1), "long": (1,), "short": (-1,)}[a.directions]
    if a.data == "MADE-UP":
        source = ev.MadeUp(a.seed, tuple(a.coins.split(",")), ev.MADE_UP_CALENDAR, trend=a.trend)
        with tempfile.TemporaryDirectory() as tmp:  # rehearsals never touch the count of real attempts
            print(ev.render(ev.evaluate(source, Path(tmp) / "log.sqlite", directions=directions, workers=a.workers)))
        return 0
    paths = _phase2_paths(a)
    try:
        source = ev.Stored(a.db, a.config, ev.load_coins(paths["coins"]).coins)
    except ev.Locked as e:
        print("LOCKED: %s" % e)
        return 1
    report = ev.evaluate(source, paths["log"], directions=directions, workers=a.workers)
    paths["report"].parent.mkdir(exist_ok=True)
    paths["report"].write_text(json.dumps(report, indent=1))
    paths["report"].with_suffix(".md").write_text(ev.render(report))
    print(ev.render(report))
    return 0


def cmd_holdout(a) -> int:
    from . import evaluate as ev
    from .validation import HoldoutUsed
    paths = _phase2_paths(a)
    try:
        source = ev.Stored(a.db, a.config, ev.load_coins(paths["coins"]).coins)
        if not paths["report"].exists():
            raise ev.Locked("run the evaluate command first")
        check = ev.open_holdout(source, json.loads(paths["report"].read_text()), a.strategy, paths["ledger"])
    except (ev.Locked, HoldoutUsed) as e:
        print("LOCKED: %s" % e)
        return 1
    print("BACKTEST, holdout, now used up. %s: %s. Needed: %s. %s" % (
        check["name"], check["found"], check["needed"], "PASS" if check["passed"] else "FAIL"))
    return 0


def cmd_spikes(a) -> int:
    from . import spike_run
    from .spike_history import Archive
    archive, store = Archive("data/spikes.sqlite", per_second=9), spike_run.Store(Path("data/spike-test"))
    try:
        if a.step != "report":
            failed = getattr(spike_run, a.step)(archive, store, threads=24)
            print("failed, run it again: " + " ".join(failed) if failed else "done")
            return 1 if failed else 0
        spikes, results = spike_run.load(archive, store)
        out = spike_run.evaluate(spikes, results, spike_run.random_buyer(archive))
        Path("reports").mkdir(exist_ok=True)
        Path("reports/spikes.md").write_text(spike_run.render(out, spikes, results))
        print("%s. Read reports/spikes.md and keep it private." % ("passed lines 1 to 12" if out["passed"] else "failed"))
        return 0
    finally:
        archive.close()


def _in_steps(a, run, folder: str, report: str, last: int, write) -> int:
    from .spike_history import Archive
    archive, store = Archive("data/spikes.sqlite", per_second=9), run.Store(Path(folder))
    try:
        if a.step == "count":
            text, enough = run.count(archive, store)
            print(text + ("" if enough else "\nToo few. The rules say: stop here and ask the owner."))
            return 0 if enough else 1
        if a.step != "report":
            failed = getattr(run, a.step)(archive, store, threads=24)
            print("failed, run it again: " + " ".join(failed) if failed else "done")
            return 1 if failed else 0
        out, text = write(archive, run.load(archive, store))
        Path("reports").mkdir(exist_ok=True)
        Path(report).write_text(text)
        print("%s. Read %s and keep it private." % ("passed lines 1 to %d" % last if out["passed"] else "failed", report))
        return 0
    finally:
        archive.close()


def cmd_breakouts(a) -> int:
    from . import breakout_run as run

    def write(archive, loaded):
        out = run.evaluate(*loaded, run.bitcoin_buyer(archive), run.random_buyer(archive))
        return out, run.render(out, *loaded)
    return _in_steps(a, run, "data/breakout-test", "reports/breakouts.md", 13, write)


def cmd_panics(a) -> int:
    from . import panic_run as run

    def write(archive, loaded):
        signals, results, crashes = loaded
        out = run.evaluate(signals, results, run.bitcoin_buyer(archive), run.random_buyer(archive))
        return out, run.render(out, signals, results, crashes, run.at_once(archive))
    return _in_steps(a, run, "data/panic-test", "reports/panics.md", 14, write)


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
                           ("import", cmd_import, "take in a recording saved by the phone app"),
                           ("health", cmd_health, "report gaps and bad data"),
                           ("proxy", cmd_proxy, "measure how far spot differs from the futures"),
                           ("universe", cmd_universe, "which coins are liquid enough, and what one contract costs"),
                           ("calibrate", cmd_calibrate, "write recorded spreads and margins to the local settings"),
                           ("size", cmd_size, "work out a position size, or why there is none"),
                           ("smoke", cmd_smoke, "run random trades to check the engine's accounts"),
                           ("rehearse", cmd_rehearse, "run the Phase 2 strategies on made-up prices"),
                           ("freeze", cmd_freeze, "freeze the coin list, once, after 14 days of recorded quotes"),
                           ("evaluate", cmd_evaluate, "apply the approved pass and fail rules"),
                           ("holdout", cmd_holdout, "spend the final holdout on one strategy that passed"),
                           ("spikes", cmd_spikes, "test whether buying spikes on Coinbase spot would have made money"),
                           ("breakouts", cmd_breakouts, "test whether buying breakouts on Coinbase spot and holding for days would have made money"),
                           ("panics", cmd_panics, "test whether buying after panic selling on Coinbase spot would have made money")):
        s = sub.add_parser(name, help=text)
        s.set_defaults(fn=fn)
        if name == "fetch":
            s.add_argument("coins", nargs="*", metavar="COIN", help="for example BTC ETH; default all")
        if name == "import":
            s.add_argument("file")
        if name == "universe":
            s.add_argument("--eurusd", type=float, required=True)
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
        if name == "rehearse":
            s.add_argument("--days", type=int, default=2_390, help="six test years plus 200 days to warm up")
            s.add_argument("--seeds", type=int, default=4, help="how many made-up histories")
            s.add_argument("--only", choices=("A-trend", "B-breakout", "C-pullback", "F-squeeze"))
        if name in ("rehearse", "evaluate"):
            s.add_argument("--workers", type=int, default=os.cpu_count() or 1)
        if name == "evaluate":
            s.add_argument("--data", choices=("REAL", "MADE-UP"), required=True)
            s.add_argument("--directions", choices=("both", "long", "short"), default="both", help="one direction counts as more attempts")
            s.add_argument("--seed", type=int, default=1, help="which made-up history")
            s.add_argument("--trend", type=float, default=0.0, help="plant an edge in the made-up prices, for example 0.2")
            s.add_argument("--coins", default="BTC,ETH", help="for made-up prices")
        if name == "holdout":
            s.add_argument("--strategy", required=True)
        if name == "spikes":
            s.add_argument("step", choices=("find", "follow", "report"))
        if name in ("breakouts", "panics"):
            s.add_argument("step", choices=("find", "count", "follow", "report"))
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
