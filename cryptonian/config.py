"""Assumptions about costs and margin, and how they become a Market for the backtester.

NONE of these numbers is a quote from an account. They are deliberately cautious guesses. Put the
real ones in config.local.json, which git ignores.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any, Dict, Optional, Union

from .backtest import Market
from .contracts import CONTRACTS, SPOT_PROXY
from .costs import CostModel
from .funding import ConstantFunding, RecordedFunding, estimate_from_closes
from .margin import MarginModel
from .sessions import in_weekly_closure
from .store import Store

DEFAULTS: Dict[str, Any] = {
    "BTC": {
        "fee_rate": 0.0005, "fee_per_contract": 0.12,     # per side, assumed standard fee
        "promo_fee_rate": None,                           # for information; never used in a test
        "half_spread_bps": 2.0, "slippage_bps": 1.0, "stop_slippage_bps": 10.0,
        "liquidation_fee_rate": 0.001,
        "margin_long": 0.25, "margin_short": 0.30,        # maintenance taken as equal to overnight initial
    },
    "ETH": {
        "fee_rate": 0.0005, "fee_per_contract": 0.12, "promo_fee_rate": None,
        "half_spread_bps": 6.0, "slippage_bps": 2.0, "stop_slippage_bps": 15.0,
        "liquidation_fee_rate": 0.001,
        "margin_long": 0.30, "margin_short": 0.35,
    },
    "close_out_ratio": 0.66,                              # the stricter of two levels Coinbase mentions
    "assumed_funding_per_hour": 0.0000125,                # about 11% a year, paid by longs only
}


def load(path: Optional[Union[str, Path]]) -> Dict[str, Any]:
    cfg = copy.deepcopy(DEFAULTS)
    if path and Path(path).exists():
        _merge(cfg, json.loads(Path(path).read_text()), "")
    return cfg


def _merge(base: Dict[str, Any], new: Dict[str, Any], where: str) -> None:
    for k, v in new.items():
        if k not in base:
            raise ValueError("unknown setting %s%s" % (where, k))
        if isinstance(base[k], dict):
            _merge(base[k], v, k + ".")
        else:
            base[k] = v


def costs_for(underlying: str, cfg: Dict[str, Any]) -> CostModel:
    c = cfg[underlying]
    return CostModel(**{k: c[k] for k in ("fee_rate", "fee_per_contract", "half_spread_bps", "slippage_bps",
                                          "stop_slippage_bps", "liquidation_fee_rate")})


def margin_for(underlying: str, cfg: Dict[str, Any]) -> MarginModel:
    return MarginModel(cfg[underlying]["margin_long"], cfg[underlying]["margin_short"], cfg["close_out_ratio"])


def build_market(store: Store, underlying: str, data: str, cfg: Dict[str, Any], start: int = 0,
                 end: int = 1 << 60) -> Market:
    """`data` is NATIVE (the contract itself) or PROXY (Coinbase spot). They are never joined."""
    spec = CONTRACTS[underlying]
    assumed = ConstantFunding(cfg["assumed_funding_per_hour"])
    spot = store.candles(SPOT_PROXY[underlying], start, end)
    if data == "NATIVE":
        bars = store.candles(spec.product_id, start, end)
        estimated = RecordedFunding(estimate_from_closes(bars, spot), assumed, label="ESTIMATED")
        funding = RecordedFunding(store.funding(spec.product_id), estimated)
        label, reference = "NATIVE " + spec.product_id, spot
    elif data == "PROXY":
        # The future is closed for an hour a week, so its proxy must not trade then either.
        bars = [b for b in spot if not in_weekly_closure(b.start)]
        funding, reference = assumed, None
        label = "PROXY %s spot for %s" % (SPOT_PROXY[underlying], spec.product_id)
    else:
        raise ValueError("data must be NATIVE or PROXY")
    if not bars:
        raise ValueError("no stored candles for %s %s; run the fetch command first" % (underlying, data))
    return Market(spec, bars, costs_for(underlying, cfg), funding, margin_for(underlying, cfg), label, reference=reference)
