"""Contract maths: size, tick, notional and profit for whole futures contracts."""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional

LONG, SHORT = 1, -1


@dataclass(frozen=True)
class ContractSpec:
    product_id: str
    underlying: str
    size: float  # units of the underlying in one contract
    tick: float
    currency: str = "USD"
    expiry: Optional[int] = None  # UTC seconds; None for perpetual-style contracts

    def notional(self, price: float, contracts: int = 1) -> float:
        return _whole(contracts) * self.size * price

    def pnl(self, direction: int, contracts: int, entry: float, exit: float) -> float:
        return direction * _whole(contracts) * self.size * (exit - entry)

    def round_price(self, price: float, how: str = "nearest") -> float:
        ratio = price / self.tick
        ticks = round(ratio)
        if how != "nearest" and abs(ratio - ticks) > 1e-6:
            ticks = math.ceil(ratio) if how == "up" else math.floor(ratio)
        return round(ticks * self.tick, 10)


def _whole(contracts: int) -> int:
    if int(contracts) != contracts:
        raise ValueError("contracts must be a whole number, got %r" % contracts)
    return int(contracts)


# Contract facts read from Coinbase's public product endpoint. The data pipeline compares
# them with the live endpoint and raises a CONTRACT_CHANGED issue if they ever differ.
BIP = ContractSpec("BIP-20DEC30-CDE", "BTC", size=0.01, tick=5.0)
ETP = ContractSpec("ETP-20DEC30-CDE", "ETH", size=0.1, tick=0.5)
CONTRACTS = {"BTC": BIP, "ETH": ETP}
SPOT_PROXY = {"BTC": "BTC-USD", "ETH": "ETH-USD"}
