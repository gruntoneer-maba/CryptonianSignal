"""Records what Coinbase does not keep: funding, open interest, spread and depth.

An hour that is not recorded is lost for good, so this process does one simple job and survives
network failures, restarts and bad replies. Candles missed while it was off are fetched again.
"""
from __future__ import annotations

import time
from typing import Callable, Dict, Sequence, Set, Tuple

from .bars import HOUR
from .coinbase import CoinbasePublic, DataError
from .contracts import CONTRACTS, ContractSpec
from .health import check_contract, check_live
from .store import Store

INTERVAL = 60
MAX_AGE = 5 * INTERVAL


class Recorder:
    def __init__(self, source: CoinbasePublic, store: Store, clock: Callable[[], float] = time.time,
                 specs: Sequence[ContractSpec] = tuple(CONTRACTS.values()), backfill_hours: int = 14 * 24):
        self.source, self.store, self._clock, self.specs = source, store, clock, specs
        self.backfill = backfill_hours * HOUR
        self._open: Dict[str, Set[str]] = {}       # problems already logged and still present
        self._checked: Dict[str, int] = {}         # last hour whose candles were fetched
        self._started = False

    def tick(self) -> None:
        now = int(self._clock())
        if not self._started:
            self._started = True
            for spec in self.specs:
                last = self.store.latest_snapshot(spec.product_id)
                if last and now - last["ts"] > MAX_AGE:
                    self.store.log(now, spec.product_id, "RECORDER_GAP", "nothing recorded for %d seconds" % (now - last["ts"]))
        for spec in self.specs:
            try:
                snap, terms = self.source.product(spec.product_id)
                self.store.save_snapshot(snap)
                issues = check_contract(spec, terms) + check_live(snap.ts, snap.ts, MAX_AGE, snap.server_time)
                self._report(now, spec.product_id, [(i.code, i.detail) for i in issues])
            except Exception as e:  # one contract's failure must not stop the other
                self._report(now, spec.product_id, [("SNAPSHOT_FAILED", repr(e))])
            try:
                self._candles(now, spec.product_id)
            except DataError as e:
                self.store.log(now, spec.product_id, "CANDLES_FAILED", str(e))

    def _candles(self, now: int, product: str) -> None:
        hour = now // HOUR
        if self._checked.get(product) == hour:
            return
        last = self.store.last_candle(product)
        # Read the last two days again as well, to catch candles that Coinbase corrected.
        start = now - self.backfill if last is None else min(last, now - 48 * HOUR)
        self.store.save_candles(product, self.source.candles(product, start // HOUR * HOUR, hour * HOUR), now)
        self._checked[product] = hour

    def _report(self, now: int, product: str, found: Sequence[Tuple[str, str]]) -> None:
        """Log a problem when it appears, not on every pass while it lasts."""
        before = self._open.get(product, set())
        for code, detail in found:
            if code not in before:
                self.store.log(now, product, code, detail)
        self._open[product] = {code for code, _ in found}

    def run(self) -> None:
        while True:
            began = time.monotonic()
            self.tick()
            time.sleep(max(1.0, INTERVAL - (time.monotonic() - began)))


def status(store: Store, now: float, specs: Sequence[ContractSpec] = tuple(CONTRACTS.values())) -> Tuple[bool, str]:
    """One line per contract, and whether all are healthy. A watchdog alarms when this is False."""
    ok, lines = True, []
    for spec in specs:
        s = store.latest_snapshot(spec.product_id)
        if s is None:
            ok = False
            lines.append("%s NEVER RECORDED" % spec.product_id)
            continue
        stale = check_live(s["ts"], int(now), MAX_AGE)
        ok = ok and not stale
        lines.append("%s %s, last record %d s ago, %d funding hours stored" % (
            spec.product_id, "STALE" if stale else "OK", now - s["ts"], len(store.funding(spec.product_id))))
    return ok, "\n".join(lines)
