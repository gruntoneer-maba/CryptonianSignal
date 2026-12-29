"""Dollar figures in euros, for the texts of alerts and emails. The screens have their own version in app/src/format.ts.

Coinbase quotes these markets in dollars, so a price keeps its dollar figure in brackets: that is the one to look for there.
Without a rate everything stays in dollars.
"""
from __future__ import annotations

import re
from typing import Any, Optional


def rate(desk: Any) -> Optional[float]:
    """Dollars for one euro, as watch.update_eurusd last read it."""
    fx = desk.get("eurusd")
    return fx["rate"] if fx else None


def figure(usd: float, eurusd: Optional[float]) -> str:
    return "€%.5g" % (usd / eurusd) if eurusd and usd / eurusd < 1e4 else "€%.0f" % (usd / eurusd) if eurusd else "$%.6g" % usd


def price(usd: float, eurusd: Optional[float]) -> str:
    return figure(usd, eurusd) + (" ($%.6g)" % usd if eurusd else "")


def short(usd: float, eurusd: Optional[float]) -> str:
    sign, x = ("€", usd / eurusd) if eurusd else ("$", usd)
    return "%s%.1fM" % (sign, x / 1e6) if x >= 999_500 else "%s%.0fK" % (sign, x / 1e3)


def whole(usd: float, eurusd: Optional[float]) -> str:
    """Rounded down, for the most that is allowed."""
    return "€%d" % int(usd / eurusd) if eurusd else "$%d" % int(usd)


def reason(text: str, eurusd: Optional[float]) -> str:
    """The sentence of a strategy, which names dollar prices."""
    return re.sub(r"(\bclose |range edge |average at |stop at )(\d[\d.]*(?:e[+-]?\d+)?)", lambda m: m.group(1) + price(float(m.group(2)), eurusd), text)
