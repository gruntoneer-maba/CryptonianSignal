"""Proves that this device gives the same signals as the computer that ran the tests.

It runs all four strategies on made-up prices and compares a fingerprint of every signal, trade and account
value with the one stored below. One different digit anywhere changes the fingerprint.
"""
from __future__ import annotations

import hashlib
import time
from typing import Any, Dict

from .backtest import Market, run
from .bars import Bar
from .config import DEFAULTS, costs_for
from .contracts import CONTRACTS
from .funding import ConstantFunding
from .margin import MarginModel
from .rehearsal import made_up_prices
from .strategies import GRIDS, variants

EXPECTED = "d7ea4afa18eeae389cd935b5b93b80b2e67fcbd5c3aa6c3cd110a55f2fe8e83f"


def fingerprint() -> Dict[str, Any]:
    prices = made_up_prices(("BTC", "ETH"), 120, 5, trend=0.2)
    digest, signals, trades = hashlib.sha256(), 0, 0
    for name in GRIDS:
        strategy = next(variants(name))
        pairs = []
        for coin, bars in prices.items():
            spec = CONTRACTS[coin]
            # Rounded to the tick, because random numbers may differ in the last digit between processors.
            rounded = [Bar(b.start, *(spec.round_price(p) for p in b[1:5]), round(b.volume, 1)) for b in bars]
            pairs.append((Market(spec, rounded, costs_for(coin, DEFAULTS), ConstantFunding(DEFAULTS["assumed_funding_per_hour"]),
                                 MarginModel(0.25, 0.30), "MADE UP", closures=False), strategy))
        r = run(pairs, 50_000.0)
        signals, trades = signals + len(r.signals), trades + len(r.trades)
        digest.update(repr((r.signals, r.trades, r.equity)).encode())
    return {"fingerprint": digest.hexdigest(), "signals": signals, "trades": trades}


def check() -> Dict[str, Any]:
    began = time.monotonic()
    found = fingerprint()
    return dict(found, same=found["fingerprint"] == EXPECTED, seconds=round(time.monotonic() - began, 1))
