"""Which coins are liquid enough to test, and what one contract costs to trade.

The limits were set before any spread or depth outside BTC and ETH had been looked at.
"""
from __future__ import annotations

import statistics
from typing import Any, Dict, List, NamedTuple, Optional, Tuple

from .bars import DAY, HOUR, resample
from .config import costs_for
from .contracts import CONTRACTS, SPOT_PROXY
from .indicators import atr
from .risk import RiskLimits, assumed_gap
from .store import Store

LIMITS = {"SPREAD": 15.0,       # median, bps, at most
          "DEPTH": 10_000.0,    # median dollars within 25 bps on the thinner side, at least
          "VOLUME": 1_000_000.0,  # median dollars a day over 30 days, at least
          "COST": 0.15,         # round trip as a share of the loss at a 4h stop, at most
          "HISTORY": 2.0}       # years of spot candles, at least
QUOTE_DAYS = 14                 # complete days of recorded quotes before the list may be frozen


class CoinStats(NamedTuple):
    underlying: str
    contract_value: float
    spread_bps: Optional[float]
    depth_usd: Optional[float]
    daily_volume_usd: Optional[float]
    cost_share_of_risk: Optional[float]
    history_years: float
    short_margin: Optional[float]
    samples: int
    round_trip_fee: float = 0.0
    minimum_equity_4h: Optional[float] = None   # USD
    minimum_equity_1h: Optional[float] = None


def verdict(s: CoinStats) -> Tuple[List[str], bool]:
    """(failed checks, whether shorts may be tested). An empty list is a pass."""
    if s.spread_bps is None or s.depth_usd is None:
        return ["NO_QUOTES"], False
    failed = []
    if s.spread_bps > LIMITS["SPREAD"]:
        failed.append("SPREAD")
    if s.depth_usd < LIMITS["DEPTH"]:
        failed.append("DEPTH")
    if s.daily_volume_usd is None or s.daily_volume_usd < LIMITS["VOLUME"]:
        failed.append("VOLUME")
    if s.cost_share_of_risk is None or s.cost_share_of_risk > LIMITS["COST"]:
        failed.append("COST")
    if s.history_years < LIMITS["HISTORY"]:
        failed.append("HISTORY")
    return failed, s.short_margin is not None and s.short_margin < 1.0


def measure(store: Store, underlying: str, cfg: Dict[str, Any], limits: RiskLimits = RiskLimits()) -> Optional[CoinStats]:
    spec = CONTRACTS[underlying]
    bars = store.candles(spec.product_id)
    if not bars:
        return None
    price = bars[-1].close
    value = spec.notional(price)
    spreads = store.recorded(spec.product_id, "spread_bps")
    bid, ask = (store.recorded(spec.product_id, c) for c in ("bid_depth_25bps", "ask_depth_25bps"))
    spread = statistics.median(spreads) if spreads else None
    depth = min(statistics.median(bid), statistics.median(ask)) * value if bid and ask else None
    days = resample(bars, DAY, bars[-1].start + HOUR)[-30:]
    volume = statistics.median(spec.notional(d.close) * d.volume for d in days) if days else None
    years = store.candle_count(SPOT_PROXY[underlying]) * HOUR / (365.25 * DAY)
    latest = store.latest_snapshot(spec.product_id)

    costs = costs_for(underlying, cfg)
    fee = 2 * costs.fee(spec, 1, price)
    half = spread / 2 if spread is not None else costs.half_spread_bps
    friction = value * (2 * half + costs.slippage_bps + costs.stop_slippage_bps) / 10_000

    def stop_loss(hours: int) -> Optional[float]:
        candles = resample(bars, hours * HOUR, bars[-1].start + HOUR)[-15:]
        return 2 * atr(candles) * spec.size if len(candles) == 15 else None

    def smallest(hours: int) -> Optional[float]:
        loss = stop_loss(hours)
        return max((loss + fee + friction) / limits.risk_per_trade, value / limits.max_leverage,
                   value * assumed_gap(underlying) / (limits.gap_share * limits.max_drawdown)) if loss else None

    four = stop_loss(4)
    return CoinStats(underlying, value, spread, depth, volume, (fee + friction) / four if four else None, years,
                     latest["overnight_short"] if latest else None, len(spreads), fee, smallest(4), smallest(1))
