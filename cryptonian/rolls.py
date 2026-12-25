"""Joins dated contracts into one series without inventing profit at the roll.

The adjusted series is for SIGNALS only. Profit must be booked on the contracts really held, and
each roll costs two fills. Dated contracts are not traded in this project today, and Coinbase does
not serve candles for expired ones, so this is tested on made-up data only.
"""
from __future__ import annotations

from typing import List, Sequence, Tuple

from .bars import HOUR, Bar


def continuous(contracts: Sequence[Tuple[int, Sequence[Bar]]], roll_before: int) -> Tuple[List[Bar], List[int]]:
    """`contracts` holds (expiry, hourly candles), nearest expiry first.

    Rolls at expiry - roll_before. Earlier prices are multiplied by new/old at the last close both
    contracts share, so every percentage move is one that a holder really experienced.
    """
    series: List[Bar] = []
    rolls: List[int] = []
    since = -1
    for i, (expiry, bars) in enumerate(contracts):
        until = expiry - roll_before if i < len(contracts) - 1 else bars[-1].start + HOUR
        part = [b for b in bars if since <= b.start < until]
        if series:
            before = {b.start: b.close for b in bars if b.start < since}
            old_last = series[-1]
            if old_last.start not in before:
                raise ValueError("no overlapping price at the roll, so the gap cannot be measured")
            k = before[old_last.start] / old_last.close
            series = [Bar(b.start, b.open * k, b.high * k, b.low * k, b.close * k, b.volume) for b in series]
        series += part
        if i < len(contracts) - 1:
            rolls.append(until)
        since = until
    return series, rolls
