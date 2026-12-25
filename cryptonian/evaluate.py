"""Runs the approved Phase 2 test from start to finish and writes down the verdict.

Order of work: every setting is run on BTC and ETH, a setting is chosen for each test year from the three
years before it, and the checks in judge.py are applied. A strategy that fails a stage never sees the next one.

Real prices stay locked until the coin list is frozen, which needs 14 days of recorded quotes.
How each open point of the protocol was settled is explained in docs/PHASE2_EVALUATION.md.
"""
from __future__ import annotations

import json
import random
from bisect import bisect_left
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from functools import lru_cache
from itertools import product
from pathlib import Path
from typing import Any, Dict, List, Mapping, NamedTuple, Optional, Sequence, Tuple, Union

from . import judge
from .backtest import Market, Outage, Result, run
from .bars import DAY, HOUR, Bar, resample
from .benchmarks import SimpleTrend
from .config import DEFAULTS, build_market, calibrate, costs_for, load, margin_for, proxy_terms
from .contracts import CONTRACTS
from .funding import ConstantFunding
from .judge import LIMITS, Check, Evidence
from .metrics import sharpe, summarise
from .regime import classify
from .rehearsal import made_up_prices
from .store import Store
from .strategies import GRIDS, build
from .strategy import Context, Decision, Strategy, stand_aside
from .stress import SpikedFunding
from .universe import measure, verdict
from .validation import ExperimentLog, Holdout, Window, neighbour_share, neighbours, walk_forward

CORE = ("BTC", "ETH")
EQUITY = 50_000.0
YEAR = 365 * DAY
QUOTE_DAYS = 14
LONG_HOLE = 30 * DAY        # a coin with a longer break than this starts after it
Key = Tuple[Any, ...]
Grids = Mapping[str, Mapping[str, Tuple[Any, ...]]]


class Locked(Exception):
    """A step was asked for before its conditions are met."""


@dataclass(frozen=True)
class Calendar:
    """The approved periods, UTC."""
    proxy_start: int = 1_451_606_400        # 2016-01-01
    native_start: int = 1_752_796_800       # 2025-07-18
    holdout_start: int = 1_782_864_000      # 2026-07-01
    train: int = 3 * YEAR
    test: int = YEAR
    embargo: int = 30 * DAY
    min_training_trades: int = 50           # the approved 100 trades in six years, in proportion

    def windows(self) -> List[Tuple[Window, Window]]:
        return walk_forward(self.proxy_start, self.native_start, self.train, self.test, self.embargo)

    def final_training(self) -> Window:
        """The training window that picks the setting for the confirmation and the holdout."""
        end = self.native_start - self.embargo
        return end - self.train, end


MADE_UP_CALENDAR = Calendar()


# Where prices come from ---------------------------------------------------------------------------
class Coin(NamedTuple):
    name: str
    shorts: bool
    half_spread_bps: float
    margin_long: float
    margin_short: float


@dataclass(frozen=True)
class Stored:
    """Real prices from the local database, with the costs that were frozen with the coin list."""
    db: str
    config: str
    listed: Tuple[Coin, ...]
    calendar: Calendar = Calendar()

    label = "REAL PRICES: Coinbase spot as a stand-in until July 2025, the futures after that"

    @property
    def coins(self) -> Tuple[str, ...]:
        return tuple(c.name for c in self.listed)

    @property
    def no_shorts(self) -> Tuple[str, ...]:
        return tuple(c.name for c in self.listed if not c.shorts)

    def markets(self, stage: str) -> Dict[str, Market]:
        cal, cfg, store = self.calendar, load(self.config), Store(self.db)
        for c in self.listed:
            cfg[c.name].update(half_spread_bps=c.half_spread_bps, margin_long=c.margin_long, margin_short=c.margin_short)
        kind, start, end = {"PROXY": ("PROXY", 0, cal.native_start), "NATIVE": ("NATIVE", cal.native_start, cal.holdout_start),
                            "HOLDOUT": ("NATIVE", cal.native_start, 1 << 60)}[stage]
        out = {}
        for name in self.coins:
            m = build_market(store, name, kind, cfg, start, end)
            out[name] = replace(m, bars=after_last_hole(m.bars))
        store.close()
        return out


@dataclass(frozen=True)
class MadeUp:
    """Random prices. `trend` plants an edge, to prove that a real one would be found."""
    seed: int
    coins: Tuple[str, ...]
    calendar: Calendar = Calendar()
    no_shorts: Tuple[str, ...] = ()
    trend: float = 0.0

    @property
    def label(self) -> str:
        return "MADE UP PRICES, seed %d, %s" % (self.seed, "planted trend of %g" % self.trend if self.trend else "no edge")

    def markets(self, stage: str) -> Dict[str, Market]:
        cal = self.calendar
        first, last = {"PROXY": (cal.proxy_start, cal.native_start), "NATIVE": (cal.native_start, cal.holdout_start),
                       "HOLDOUT": (cal.native_start, cal.holdout_start + 180 * DAY)}[stage]
        out = {}
        for coin, bars in _made_up(self).items():
            spec, costs = proxy_terms(CONTRACTS[coin], costs_for(coin, DEFAULTS), bars[0].close)
            spec = replace(spec, size=5.0 / bars[0].open)  # small, as a random price can climb until one contract is too big
            out[coin] = Market(spec, _between(bars, first, last), costs, ConstantFunding(DEFAULTS["assumed_funding_per_hour"]),
                               margin_for(coin, DEFAULTS), "MADE UP", closures=False)
        return out


Source = Union[Stored, MadeUp]


@lru_cache(maxsize=2)
def _made_up(source: MadeUp) -> Dict[str, List[Bar]]:
    cal = source.calendar
    days = (cal.holdout_start - cal.proxy_start) // DAY + 180
    return made_up_prices(source.coins, days, source.seed, start=cal.proxy_start, trend=source.trend)


@lru_cache(maxsize=6)
def _markets(source: Source, stage: str) -> Dict[str, Market]:
    return source.markets(stage)


def after_last_hole(bars: Sequence[Bar]) -> Sequence[Bar]:
    cut = 0
    for i in range(1, len(bars)):
        if bars[i].start - bars[i - 1].start > LONG_HOLE:
            cut = i
    return bars[cut:]


def _between(bars: Sequence[Bar], first: int, last: int) -> Sequence[Bar]:
    return bars[bisect_left(bars, (first,)):bisect_left(bars, (last,))]


# One run ------------------------------------------------------------------------------------------
class _Gate:
    """Lets a strategy watch the warm-up period without trading, and leaves out what is not tested."""

    def __init__(self, inner: Strategy, start: int, directions: Tuple[int, ...], no_shorts: Tuple[str, ...]):
        self.inner, self.start, self.directions, self.no_shorts = inner, start, directions, no_shorts
        self.name, self.timeframe, self.lookback, self.params = inner.name, inner.timeframe, inner.lookback, inner.params

    def decide(self, ctx: Context) -> Decision:
        if ctx.now < self.start:
            return stand_aside("warming up")
        d = self.inner.decide(ctx)
        if ctx.position is None and d.action in ("LONG", "SHORT"):
            side = 1 if d.action == "LONG" else -1
            if side not in self.directions or (side < 0 and ctx.underlying in self.no_shorts):
                return stand_aside("this direction is not tested here")
        return d


def run_window(source: Source, stage: str, coins: Sequence[str], strategy: Strategy, start: int, end: int,
               directions: Tuple[int, ...] = (1, -1), cost_multiplier: float = 1.0, outages: Sequence[Outage] = (),
               spike: Optional[int] = None) -> Result:
    """Trade from `start` to `end` with a fresh account. Earlier candles only warm the strategy up."""
    warm = start - strategy.lookback * strategy.timeframe - 10 * DAY
    markets, pairs = _markets(source, stage), []
    for coin in coins:
        m = markets[coin]
        bars = _between(m.bars, warm, end)
        if not bars or bars[-1].start < start:
            continue
        funding = SpikedFunding(m.funding, spike, spike + LIMITS["spike_hours"] * HOUR, LIMITS["spike_rate"]) if spike else m.funding
        pairs.append((replace(m, bars=bars, costs=m.costs.scaled(cost_multiplier), funding=funding,
                              reference=_between(m.reference, warm, end) if m.reference else m.reference),
                      _Gate(strategy, start, directions, source.no_shorts)))
    if not pairs:
        return idle(start, end)
    r = run(pairs, EQUITY, outages=[o for o in outages if start <= o.start < end])
    r.equity = [e for e in r.equity if e[0] > start]
    return r


def idle(start: int, end: int) -> Result:
    """A period without any trade."""
    return Result(EQUITY, (), equity=[(t, EQUITY) for t in range(start + HOUR, end + 1, HOUR)])


# Choosing settings --------------------------------------------------------------------------------
class Score(NamedTuple):
    sharpe: float
    trades: int
    growth: float
    returns: Tuple[float, ...]


def _score(job) -> Score:
    source, name, params, window, directions = job
    r = run_window(source, "PROXY", CORE, build(name, params), *window, directions=directions)
    values = judge.returns([r])
    return Score(judge.daily_sharpe(values), len(r.trades), judge.net([r]), tuple(values))


def choose(scores: Mapping[Key, Tuple[float, int]], minimum: int) -> Optional[Key]:
    """The highest Sharpe ratio among settings that traded enough. The first one wins a tie."""
    able = [k for k, s in scores.items() if s[1] >= minimum]
    return max(able, key=lambda k: scores[k][0]) if able else None


def _full(job) -> Result:
    source, stage, coins, name, params, window, kw = job
    strategy = SimpleTrend() if name == "benchmark" else build(name, params)
    return run_window(source, stage, coins, strategy, *window, **kw)


class _Pool:
    """Runs jobs side by side, or in this process if there is only one worker."""

    def __init__(self, source: Source, workers: int):
        _markets(source, "PROXY")       # loaded once here, so that forked workers share it
        self.pool = ProcessPoolExecutor(workers) if workers > 1 else None

    def map(self, fn, jobs: Sequence[Any]) -> List[Any]:
        return list(self.pool.map(fn, jobs, chunksize=1) if self.pool else map(fn, jobs))

    def __enter__(self):
        return self

    def __exit__(self, *_):
        if self.pool:
            self.pool.shutdown()


# The procedure ------------------------------------------------------------------------------------
def evaluate(source: Source, log_path: Union[str, Path], grids: Optional[Grids] = None, directions: Tuple[int, ...] = (1, -1),
             workers: int = 1) -> Dict[str, Any]:
    grids, cal = grids or GRIDS, source.calendar
    train = [w[0] for w in cal.windows()] + [cal.final_training()]
    test = [w[1] for w in cal.windows()]
    log = ExperimentLog(log_path)
    with _Pool(source, workers) as pool:
        # 1. Every setting on every window. All are logged before any verdict exists.
        keys = [(name, key) for name, grid in grids.items() for key in product(*grid.values())]
        jobs = [(source, name, dict(zip(grids[name], key)), w, directions) for name, key in keys for w in train + test]
        done = iter(pool.map(_score, jobs))
        scores: Dict[str, Dict[Key, List[Score]]] = {}
        for name, key in keys:
            row = [next(done) for _ in train + test]
            scores.setdefault(name, {})[key] = row
            years = [x for s in row[len(train):] for x in s.returns]
            log.record(name, dict(zip(grids[name], key), directions=list(directions)), source.label, judge.daily_sharpe(years))
        trials = max(log.trials(), sum(len(list(product(*g.values()))) for g in GRIDS.values()))
        attempts = _Attempts(source, pool, directions, train, test, log.sharpes(), trials)
        strategies = [attempts.judge(name, grids[name], scores[name]) for name in grids]
    log.db.close()
    return {"data": source.label, "coins": list(source.coins), "no_shorts": list(source.no_shorts), "directions": list(directions),
            "trials": trials, "test_years": [list(w) for w in test], "strategies": strategies}


class _Attempts:
    def __init__(self, source, pool, directions, train, test, trial_sharpes, trials):
        self.source, self.pool, self.directions, self.train, self.test = source, pool, directions, train, test
        self.trial_sharpes, self.trials = trial_sharpes, trials
        self.benchmarks: Dict[Tuple[str, ...], Dict[str, Optional[float]]] = {}
        btc = resample(_markets(source, "PROXY")["BTC"].bars, 4 * HOUR, now=1 << 60)
        self.regimes = dict(zip((b.start for b in btc), classify(btc)))

    def judge(self, name: str, grid: Mapping[str, Tuple[Any, ...]], scores: Dict[Key, List[Score]]) -> Dict[str, Any]:
        minimum, n = self.source.calendar.min_training_trades, len(self.train)
        picks = [choose({k: (s[i].sharpe, s[i].trades) for k, s in scores.items()}, minimum) for i in range(n)]
        chosen, final = picks[:-1], picks[-1]
        named = lambda key: dict(zip(grid, key)) if key else None
        out: Dict[str, Any] = {
            "strategy": name, "verdict": "FAIL", "final": named(final), "directions": list(self.directions),
            "windows": [{"start": w[0], "end": w[1], "setting": named(k)} for w, k in zip(self.test, chosen)],
            "BTC and ETH": None, "all coins": None, "confirmation": None, "holdout": None, "deflated": 0.0, "past_r": []}

        near = neighbours(grid, final) if final else []
        growth = {k: sum(s.growth for s in scores[k][n:]) for k in near}
        core, runs = self._group(name, grid, chosen, CORE, neighbour_share(growth, grid, final) if near else 0.0)
        out["BTC and ETH"] = core
        if final is None or not all(c["passed"] for c in core["checks"]):
            return out

        coins = self.source.coins
        results = self._years(name, grid, [k for k in near for _ in self.test], self.test * len(near), coins)
        growth = {k: judge.net(results[i * len(self.test):(i + 1) * len(self.test)]) for i, k in enumerate(near)}
        whole, runs = self._group(name, grid, chosen, coins, neighbour_share(growth, grid, final))
        whole["checks"] += [_plain(judge.line_13(runs, coins)), _plain(judge.line_14(self._stressed(name, grid, chosen, coins, runs)))]
        out["all coins"], out["past_r"] = whole, judge.r_multiples(runs)
        out["deflated"] = judge.deflated(judge.returns(runs), self.trial_sharpes, self.trials)
        if not all(c["passed"] for c in whole["checks"]):
            return out

        cal = self.source.calendar
        r = _full((self.source, "NATIVE", coins, name, named(final), (cal.native_start, cal.holdout_start), {"directions": self.directions}))
        check = judge.line_15(r, out["past_r"])
        out["confirmation"] = {"checks": [_plain(check)], "figures": summarise(r)}
        out["verdict"] = "CANDIDATE" if check.passed else "FAIL"
        return out

    def _years(self, name, grid, picks, windows, coins, kws=None) -> List[Result]:
        kws = kws or [{}] * len(picks)
        jobs = [(self.source, "PROXY", coins, name, dict(zip(grid, k)), w, dict(kw, directions=self.directions))
                for k, w, kw in zip(picks, windows, kws) if k]
        done = iter(self.pool.map(_full, jobs))
        return [next(done) if k else idle(*w) for k, w in zip(picks, windows)]

    def _group(self, name, grid, chosen, coins, share) -> Tuple[Dict[str, Any], List[Result]]:
        years = len(self.test)
        both = self._years(name, grid, chosen * 2, self.test * 2, coins, [{}] * years + [{"cost_multiplier": 2.0}] * years)
        runs, doubled = both[:years], both[years:]
        checks = judge.lines_1_to_12(Evidence(runs, doubled, self.trial_sharpes, self.trials, self._benchmarks(tuple(coins)), share,
                                              self.directions))
        merged = Result(EQUITY, tuple(sorted({x for r in runs for x in r.labels})), trades=[t for r in runs for t in r.trades],
                        liquidations=sum(r.liquidations for r in runs), halted=next((r.halted for r in runs if r.halted), None))
        for r in runs:
            merged.blocks.update(r.blocks)
            merged.funding_hours.update(r.funding_hours)
        curve = judge.joined_equity(runs)[1:]
        merged.equity = [(t, EQUITY * v) for t, v in zip((e[0] for r in runs for e in r.equity), curve)]
        return {"checks": [_plain(c) for c in checks], "figures": summarise(merged, regime_at=self._regime)}, runs

    def _regime(self, ts: int) -> str:
        return self.regimes.get(ts - ts % (4 * HOUR) - 4 * HOUR, "unknown")

    def _benchmarks(self, coins: Tuple[str, ...]) -> Dict[str, Optional[float]]:
        if coins not in self.benchmarks:
            jobs = [(self.source, "PROXY", coins, "benchmark", {}, w, {}) for w in self.test]
            trend = sharpe(judge.returns(self.pool.map(_full, jobs)))
            days = resample(_between(_markets(self.source, "PROXY")["BTC"].bars, self.test[0][0] - DAY, self.test[-1][1]), DAY, now=1 << 60)
            self.benchmarks[coins] = {"cash": 0.0, "spot BTC": sharpe([b.close / a.close - 1 for a, b in zip(days, days[1:])]),
                                      "simple trend": trend}
        return self.benchmarks[coins]

    def _stressed(self, name, grid, chosen, coins, runs) -> List[Result]:
        """The same years with 50 outages and, each year, a funding spike when the position was largest."""
        rnd = random.Random(17)
        hours = range(self.test[0][0], self.test[-1][1], HOUR)
        outages = [Outage(t, t + LIMITS["outage_hours"] * HOUR, False) for t in sorted(rnd.sample(hours, int(LIMITS["outages"])))]
        kws = []
        for r in runs:
            size = lambda e: sum(h.spec.notional(h.mark, h.contracts) for h in e[2])
            kws.append({"outages": outages, "spike": max(r.exposure, key=size)[0] if r.exposure else None})
        return self._years(name, grid, chosen, self.test, coins, kws)


def _plain(c: Check) -> Dict[str, Any]:
    return dict(c._asdict())


# The holdout --------------------------------------------------------------------------------------
def open_holdout(source: Source, report: Mapping[str, Any], name: str, ledger: Union[str, Path]) -> Dict[str, Any]:
    """Line 16. Spends the holdout on the one best candidate. It cannot be repeated."""
    candidates = [s for s in report["strategies"] if s["verdict"] == "CANDIDATE"]
    mine = next((s for s in candidates if s["strategy"] == name), None)
    if mine is None:
        raise Locked("%s did not pass lines 1 to 15, so it may not see the holdout" % name)
    best = max(candidates, key=lambda s: s["deflated"])
    if best is not mine:
        raise Locked("only the strongest candidate may use the holdout, and that is " + best["strategy"])
    start = source.calendar.holdout_start
    bars = Holdout(start, ledger).open(_markets(source, "HOLDOUT")["BTC"].bars, name)
    r = run_window(source, "HOLDOUT", source.coins, build(name, mine["final"]), start, bars[-1].start + HOUR,
                   directions=tuple(mine["directions"]))
    return _plain(judge.line_16(r, mine["past_r"]))


# The frozen coin list -----------------------------------------------------------------------------
@dataclass(frozen=True)
class CoinList:
    frozen: int
    coins: Tuple[Coin, ...]


def freeze_coins(store: Store, path: Union[str, Path], cfg: Mapping[str, Any], now: int) -> CoinList:
    """Apply the approved liquidity limits to the recorded quotes and write the list, once."""
    if Path(path).exists():
        raise Locked("the coin list is already frozen in %s" % path)
    days = {u: store.quote_days(CONTRACTS[u].product_id) for u in CONTRACTS}
    short = ["%s has %d" % (u, d) for u, d in days.items() if d < QUOTE_DAYS and (u in CORE or d > 0)]
    if short:
        raise Locked("each coin needs %d days of recorded quotes: %s" % (QUOTE_DAYS, ", ".join(short)))
    settings = json.loads(json.dumps(DEFAULTS))
    for coin, values in cfg.items():
        settings[coin] = {**settings[coin], **values} if isinstance(values, Mapping) else values
    recorded = calibrate(store, minimum_samples=QUOTE_DAYS * 20)
    coins = []
    for u, values in recorded.items():
        settings[u].update(values)
        stats = measure(store, u, settings)
        failed, shorts = verdict(stats) if stats else (["NO_CANDLES"], False)
        if not failed:
            coins.append(Coin(u, shorts, values["half_spread_bps"], values["margin_long"], values["margin_short"]))
    missing = [c for c in CORE if c not in [x.name for x in coins]]
    if missing:
        raise Locked("%s must pass the liquidity limits first" % " and ".join(missing))
    out = CoinList(now, tuple(coins))
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "x") as f:
        json.dump({"frozen": now, "coins": [c._asdict() for c in coins]}, f, indent=2)
    return out


def load_coins(path: Union[str, Path]) -> CoinList:
    if not Path(path).exists():
        raise Locked("real prices stay locked until the coin list is frozen. That needs %d days of recorded quotes, "
                     "then the freeze command" % QUOTE_DAYS)
    d = json.loads(Path(path).read_text())
    return CoinList(d["frozen"], tuple(Coin(**c) for c in d["coins"]))


# The report ---------------------------------------------------------------------------------------
def render(report: Mapping[str, Any]) -> str:
    out = ["# Phase 2 evaluation", "", "**BACKTEST on %s.** %d attempts counted." % (report["data"], report["trials"]), "",
           "| Strategy | Verdict | Failed checks |", "|---|---|---|"]
    for s in report["strategies"]:
        failed = ["%s (%s)" % (c["rule"], stage) for stage in ("BTC and ETH", "all coins", "confirmation") if s[stage]
                  for c in s[stage]["checks"] if not c["passed"]]
        out.append("| %s | %s | %s |" % (s["strategy"], s["verdict"], ", ".join(failed) or "none"))
    if not any(s["verdict"] == "CANDIDATE" for s in report["strategies"]):
        out += ["", "**No strategy passed. No edge was found, and paper trading does not start.**"]
    for s in report["strategies"]:
        out += ["", "## " + s["strategy"]]
        for stage in ("BTC and ETH", "all coins", "confirmation"):
            if not s[stage]:
                out += ["", "%s: not run, because an earlier stage failed." % (stage[0].upper() + stage[1:])]
                continue
            out += ["", "### " + stage[0].upper() + stage[1:], "", "| # | Check | Result | Needed | |", "|---|---|---|---|---|"]
            out += ["| %d | %s | %s | %s | %s |" % (c["rule"], c["name"], c["found"], c["needed"], "pass" if c["passed"] else "**FAIL**")
                    for c in s[stage]["checks"]]
            f = s[stage]["figures"]
            out += ["", "Yearly return %s, Sortino %s, longest losing streak %d, funding %+.0f, fees %.0f dollars." % (
                "unknown" if f["annual_return"] is None else "%+.1f%%" % (100 * f["annual_return"]),
                "none" if f["sortino"] is None else "%.2f" % f["sortino"], f["longest_losing_streak"], f["funding"], f["fees"])]
            for title in ("by_direction", "by_year", "by_regime", "by_underlying"):
                if f.get(title):
                    out.append("- %s: %s" % (title[3:].capitalize(), ", ".join(
                        "%s %d trades %+.2f" % (k, v["trades"], v["expectancy_r"]) for k, v in f[title].items())))
        out += ["", "Settings by test year: " + "; ".join(
            "none" if not w["setting"] else ", ".join("%s %g" % (k, v / HOUR if k == "timeframe" else v) for k, v in w["setting"].items())
            for w in s["windows"])]
    return "\n".join(out) + "\n"
