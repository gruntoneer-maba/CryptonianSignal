"""Assumptions about costs and margin, and how they become a Market for the backtester.

NONE of these numbers is a quote from an account. They are deliberately cautious guesses. Put the
real ones in config.local.json, which git ignores.
"""
from __future__ import annotations

import copy
import json
import statistics
from pathlib import Path
from dataclasses import replace
from typing import Any, Dict, Optional, Tuple, Union

from .backtest import Market
from .bars import Bar
from .contracts import CONTRACTS, SPOT_PROXY, SPOT_UNITS, ContractSpec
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
    # Smaller coins: placeholders only. Run the calibrate command to use recorded spreads and margins.
    **{u: {"fee_rate": 0.0005, "fee_per_contract": 0.12, "promo_fee_rate": None, "half_spread_bps": 10.0,
           "slippage_bps": 5.0, "stop_slippage_bps": 30.0, "liquidation_fee_rate": 0.001,
           "margin_long": 0.60, "margin_short": 1.00} for u in CONTRACTS if u not in ("BTC", "ETH")},
    "close_out_ratio": 0.66,                              # the stricter of two levels Coinbase mentions
    "assumed_funding_per_hour": 0.0000125,                # about 11% a year, paid by longs only
}

# Spot candles whose prints contradict the hours on both sides, all just after exchange outages.
# Found by the health check and confirmed by hand. They become gaps, which block signals for a day.
# Real crashes, such as March 2020 or the ETH flash crash of June 2017, are kept.
MISPRINTS = {
    "BTC-USD": (1_488_326_400, 1_492_297_200),   # 2017-03-01 00:00, 2017-04-15 23:00 UTC
    "ETH-USD": (1_488_326_400, 1_492_297_200),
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


PROXY_TICK = 1e-8   # practically none: the cost of today's tick is already in the spread, in proportion


def proxy_terms(spec: ContractSpec, costs: CostModel, reference_price: float) -> Tuple[ContractSpec, CostModel]:
    """Turn fixed-dollar costs into a percentage at today's price, for prices from years ago.

    A 5-dollar tick and a fixed fee per contract are small at 50,000 and absurd at 500. The contract
    did not exist then, so the fair question is what the trade would cost in proportion today.
    One side effect: contracts are tiny at old prices, so whole-contract rounding is understated.
    Only NATIVE data tests that properly.
    """
    fixed = costs.fee_per_contract / spec.notional(reference_price)
    rounding = 0.5 * spec.tick / reference_price * 10_000
    return (replace(spec, tick=PROXY_TICK),
            replace(costs, fee_rate=costs.fee_rate + fixed, fee_per_contract=0.0,
                    half_spread_bps=costs.half_spread_bps + rounding))


def calibrate(store: Store, minimum_samples: int = 1_000) -> Dict[str, Dict[str, float]]:
    """Recorded median spread and latest overnight margin, for coins with enough samples."""
    out = {}
    for u, spec in CONTRACTS.items():
        spreads = store.recorded(spec.product_id, "spread_bps")
        last = store.latest_snapshot(spec.product_id)
        if last and len(spreads) >= minimum_samples and last["overnight_long"] and last["overnight_short"]:
            out[u] = {"half_spread_bps": statistics.median(spreads) / 2,
                      "margin_long": last["overnight_long"], "margin_short": last["overnight_short"]}
    return out


def build_market(store: Store, underlying: str, data: str, cfg: Dict[str, Any], start: int = 0,
                 end: int = 1 << 60) -> Market:
    """`data` is NATIVE (the contract itself) or PROXY (Coinbase spot). They are never joined."""
    spec = CONTRACTS[underlying]
    assumed = ConstantFunding(cfg["assumed_funding_per_hour"])
    costs = costs_for(underlying, cfg)
    k = SPOT_UNITS.get(underlying, 1.0)
    spot = [Bar(b.start, b.open * k, b.high * k, b.low * k, b.close * k, b.volume) if k != 1 else b
            for b in store.candles(SPOT_PROXY[underlying], start, end)]
    if data == "NATIVE":
        bars = store.candles(spec.product_id, start, end)
        estimated = RecordedFunding(estimate_from_closes(bars, spot), assumed, label="ESTIMATED")
        funding = RecordedFunding(store.funding(spec.product_id), estimated)
        label, reference = "NATIVE " + spec.product_id, spot
    elif data == "PROXY":
        # The future is closed for an hour a week, so its proxy must not trade then either.
        bars = [b for b in spot if not in_weekly_closure(b.start) and b.start not in MISPRINTS.get(SPOT_PROXY[underlying], ())]
        funding, reference = assumed, None
        last = store.last_candle(spec.product_id)
        if last is None:
            raise ValueError("the proxy needs at least one candle of the real contract to scale its costs")
        spec, costs = proxy_terms(spec, costs, store.candles(spec.product_id, last)[0].close)
        label = "PROXY %s spot for %s" % (SPOT_PROXY[underlying], spec.product_id)
    else:
        raise ValueError("data must be NATIVE or PROXY")
    if not bars:
        raise ValueError("no stored candles for %s %s; run the fetch command first" % (underlying, data))
    return Market(spec, bars, costs, funding, margin_for(underlying, cfg), label, reference=reference)
