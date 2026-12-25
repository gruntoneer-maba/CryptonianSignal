"""Risk engine: size first, leverage second, and every reason to refuse a trade."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import List, NamedTuple, Optional, Sequence

from .bars import DAY
from .contracts import ContractSpec
from .costs import CostModel
from .margin import MarginModel, liquidation_price

# The sudden gap each coin is assumed capable of. BTC, ETH and gold use the owner's 30% case. Smaller
# coins have fallen further than that within hours, so they get 50% and therefore less leverage.
CORE_GAP, OTHER_GAP = 0.30, 0.50


def assumed_gap(underlying: str) -> float:
    return CORE_GAP if underlying in ("BTC", "ETH", "PAXG") else OTHER_GAP


def bet_group(underlying: str) -> str:
    """Positions in one group and one direction count as a single bet. PAXG follows gold, not crypto."""
    return "gold" if underlying == "PAXG" else "crypto"


@dataclass(frozen=True)
class RiskLimits:
    """Defaults are the owner's rules. Values looser than a hard cap are refused."""
    risk_per_trade: float = 0.0025
    max_leverage: float = 0.33
    daily_loss: float = 0.01
    weekly_loss: float = 0.03
    max_drawdown: float = 0.10
    margin_stress: float = 1.5            # liquidation must stay safe if margin rates rise this much
    liquidation_distance: float = 2.0     # liquidation at least this many stop distances away
    gap_share: float = 0.8                # fill only this much of the gap limit, as open positions grow with the price
    daily_cooldown: int = DAY
    weekly_cooldown: int = 7 * DAY

    _CAPS = {"risk_per_trade": 0.005, "max_leverage": 0.33, "daily_loss": 0.01,
             "weekly_loss": 0.03, "max_drawdown": 0.10, "gap_share": 1.0}

    def __post_init__(self):
        for name, cap in self._CAPS.items():
            if not 0 < getattr(self, name) <= cap:
                raise ValueError("%s must be above 0 and at most %s" % (name, cap))
        if self.margin_stress < 1 or self.liquidation_distance < 1:
            raise ValueError("margin_stress and liquidation_distance must be at least 1")



class OpenRisk(NamedTuple):
    underlying: str
    direction: int
    risk: float          # loss still possible if its stop is hit
    notional: float
    maintenance: float


@dataclass
class Sizing:
    contracts: int
    blocks: List[str] = field(default_factory=list)
    loss_if_stopped: float = 0.0
    notional: float = 0.0
    effective_leverage: float = 0.0  # whole account, including positions already open
    margin_needed: float = 0.0
    liquidation: Optional[float] = None


def loss_per_contract(spec: ContractSpec, direction: int, entry: float, stop: float, costs: CostModel) -> float:
    exit_fill = costs.fill(spec, -direction, stop, stop=True)
    return -spec.pnl(direction, 1, entry, exit_fill) + costs.fee(spec, 1, entry) + costs.fee(spec, 1, exit_fill)


def size_position(spec: ContractSpec, direction: int, entry: float, stop: float, equity: float,
                  open_risks: Sequence[OpenRisk], costs: CostModel, margin: MarginModel,
                  limits: RiskLimits) -> Sizing:
    """`entry` is the expected fill. Returns zero contracts and the reasons if anything is wrong."""
    if equity <= 0:
        return Sizing(0, ["NO_EQUITY"])
    if stop <= 0 or (entry - stop) * direction <= 0:
        return Sizing(0, ["INVALID_STOP"])
    if any(o.underlying == spec.underlying for o in open_risks):
        return Sizing(0, ["ALREADY_IN_POSITION"])

    per_contract = loss_per_contract(spec, direction, entry, stop, costs)
    budget = limits.risk_per_trade * equity
    used = sum(max(0.0, o.risk) for o in open_risks
               if o.direction == direction and bet_group(o.underlying) == bet_group(spec.underlying))
    by_risk = _floor((budget - used) / per_contract)
    if by_risk < 1:
        only_this = _floor(budget / per_contract) < 1
        return Sizing(0, ["SMALLEST_CONTRACT_EXCEEDS_RISK" if only_this else "SAME_DIRECTION_RISK_USED"])

    held = sum(o.notional for o in open_risks)
    by_leverage = _floor((limits.max_leverage * equity - held) / spec.notional(entry))
    if by_leverage < 1:
        return Sizing(0, ["LEVERAGE_CAP"])

    allowance = limits.gap_share * limits.max_drawdown * equity - sum(o.notional * assumed_gap(o.underlying) for o in open_risks)
    by_gap = _floor(allowance / (spec.notional(entry) * assumed_gap(spec.underlying)))
    if by_gap < 1:
        return Sizing(0, ["GAP_ALLOWANCE_USED"])

    n = min(by_risk, by_leverage, by_gap)
    other = sum(o.maintenance for o in open_risks)
    notional = spec.notional(entry, n)
    needed = margin.rate(direction) * notional
    if needed + other > equity:
        return Sizing(0, ["NOT_ENOUGH_MARGIN"])

    stressed = liquidation_price(spec, direction, n, entry, equity, margin.stressed(limits.margin_stress),
                                 other_maintenance=other * limits.margin_stress)
    if stressed is not None and abs(stressed - entry) < limits.liquidation_distance * abs(entry - stop):
        return Sizing(0, ["LIQUIDATION_TOO_CLOSE"])

    return Sizing(n, [], per_contract * n, notional, (held + notional) / equity, needed,
                  liquidation_price(spec, direction, n, entry, equity, margin, other_maintenance=other))


def _floor(x: float) -> int:
    return max(0, math.floor(x + 1e-9))


class LossGuard:
    """Daily and weekly loss limits with a cooldown, and a permanent halt at maximum drawdown.

    Days and weeks are UTC; weeks start on Monday.
    """

    def __init__(self, limits: RiskLimits, equity: float, start: int):
        self.limits = limits
        self.peak = self.day_open = self.week_open = self.last = equity
        self.day, self.week = _day(start), _week(start)
        self.until, self.reason, self.halted = 0, None, False

    def update(self, ts: int, equity: float) -> Optional[str]:
        """Record equity. Returns the limit that was newly hit, if any."""
        self.blocked(ts)  # clears a cooldown that has ended
        if _day(ts) != self.day:
            self.day, self.day_open = _day(ts), self.last
        if _week(ts) != self.week:
            self.week, self.week_open = _week(ts), self.last
        self.last = equity
        self.peak = max(self.peak, equity)
        if self.halted:
            return None
        lim = self.limits
        if _hit(equity, self.peak, lim.max_drawdown):
            self.halted, self.reason = True, "DRAWDOWN_HALT"
            return self.reason
        if _hit(equity, self.week_open, lim.weekly_loss):
            return self._cool(ts + lim.weekly_cooldown, "WEEKLY_LOSS_LIMIT")
        if _hit(equity, self.day_open, lim.daily_loss):
            return self._cool(ts + lim.daily_cooldown, "DAILY_LOSS_LIMIT")
        return None

    def _cool(self, until: int, reason: str) -> Optional[str]:
        new = self.reason != reason
        if until > self.until and new:
            self.until, self.reason = until, reason
            return reason
        return None

    def blocked(self, ts: int) -> Optional[str]:
        if self.halted:
            return self.reason
        if ts >= self.until:
            self.reason = None
        return self.reason


def _hit(equity: float, reference: float, limit: float) -> bool:
    return equity <= reference * (1 - limit) + 1e-9


def _day(ts: int) -> int:
    return ts // DAY


def _week(ts: int) -> int:
    return (ts // DAY + 3) // 7  # 1970-01-01 was a Thursday
