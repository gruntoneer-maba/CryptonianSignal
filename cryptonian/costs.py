"""Trading costs. Every default elsewhere in the project is an assumption, not an account quote."""
from __future__ import annotations

from dataclasses import dataclass

from .contracts import ContractSpec


@dataclass(frozen=True)
class CostModel:
    fee_rate: float           # standard fee per side, never a promotional one
    fee_per_contract: float   # fixed part per contract per side, on top of the percentage
    half_spread_bps: float
    slippage_bps: float
    stop_slippage_bps: float
    liquidation_fee_rate: float
    multiplier: float = 1.0

    def scaled(self, k: float) -> "CostModel":
        return CostModel(self.fee_rate, self.fee_per_contract, self.half_spread_bps, self.slippage_bps,
                         self.stop_slippage_bps, self.liquidation_fee_rate, self.multiplier * k)

    def fee(self, spec: ContractSpec, contracts: int, price: float) -> float:
        return self.multiplier * contracts * (self.fee_rate * spec.notional(price) + self.fee_per_contract)

    def liquidation_fee(self, spec: ContractSpec, contracts: int, price: float) -> float:
        return self.multiplier * self.liquidation_fee_rate * spec.notional(price, contracts)

    def fill(self, spec: ContractSpec, side: int, price: float, stop: bool = False) -> float:
        """Price actually paid (side +1) or received (side -1), rounded against you."""
        bps = self.half_spread_bps + (self.stop_slippage_bps if stop else self.slippage_bps)
        raw = price * (1 + side * self.multiplier * bps / 10_000)
        return max(spec.tick, spec.round_price(raw, "up" if side > 0 else "down"))
