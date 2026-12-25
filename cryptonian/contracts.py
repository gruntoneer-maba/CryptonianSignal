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


# Contract facts read from Coinbase's public product endpoint on 25 December 2026: every
# perpetual-style crypto future on the venue. PAXG is a token backed by gold. The recorder compares
# them with the live endpoint and logs CONTRACT_CHANGED if one ever differs. The order is the priority
# when two signals arrive in the same hour, because all coins share one risk budget.
_TERMS = (
    ("BTC", "BIP", 0.01, 5.0), ("ETH", "ETP", 0.1, 0.5), ("SOL", "SLP", 5, 0.01), ("XRP", "XPP", 500, 0.0001),
    ("ZEC", "ZEC", 1, 0.05), ("HYPE", "HYP", 10, 0.01), ("NEAR", "NER", 500, 0.0001), ("ENA", "ENA", 5000, 0.00001),
    ("XLM", "XLP", 5000, 0.00001), ("AAVE", "AVE", 5, 0.01), ("SUI", "SUP", 500, 0.0001), ("LINK", "LNP", 50, 0.001),
    ("ADA", "ADP", 1000, 0.0001), ("DOGE", "DOP", 5000, 0.00001), ("ONDO", "OND", 1000, 0.0001),
    ("PEPE", "PEP", 100000, 0.000001), ("HBAR", "HEP", 5000, 0.00001), ("LTC", "LCP", 5, 0.01),
    ("BNB", "BNB", 1, 0.05), ("BCH", "BCP", 1, 0.05), ("AVAX", "AVP", 10, 0.01), ("DOT", "POP", 100, 0.001),
    ("SHIB", "SHP", 10000, 0.00001), ("PAXG", "PAU", 1, 0.1),
)
CONTRACTS = {u: ContractSpec(code + "-20DEC30-CDE", u, float(size), tick) for u, code, size, tick in _TERMS}
SPOT_PROXY = {u: u + "-USD" for u in CONTRACTS}
SPOT_UNITS = {"PEPE": 1000.0, "SHIB": 1000.0}  # these futures quote the price of 1,000 coins
