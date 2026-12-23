"""How much money was put in by a given day, and from when the recorded net worth can be compared with it. Pure functions.

A snapshot holds only what was in the tracker that day. While old holdings were still being entered, net worth rose
because of the typing, not because of growth.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Optional

_LATE = timedelta(days=31)      # a statement arrives up to a month after the purchase
_MATERIAL = 0.01                # of the money put in by then


@dataclass(frozen=True)
class TrackedHolding:
    entered_on: date
    cashflows: list[tuple[date, float]]     # money in < 0 < money out
    closed_on: Optional[date] = None


def net_put_in(holdings: list[TrackedHolding], day: date) -> float:
    """Payments less everything that came back, up to and including the day."""
    return round(-sum(amount for h in holdings for when, amount in h.cashflows if when <= day), 2)


def tracked_since(holdings: list[TrackedHolding]) -> Optional[date]:
    """The last day a sizeable older holding was entered, or None if none ever was."""
    late: dict[date, float] = {}
    for h in holdings:
        if not h.cashflows or h.entered_on - min(h.cashflows)[0] <= _LATE:
            continue
        if h.closed_on is None or h.closed_on > h.entered_on:
            late[h.entered_on] = late.get(h.entered_on, 0.0) + net_put_in([h], h.entered_on)
    sizeable = [day for day, amount in late.items() if amount > _MATERIAL * net_put_in(holdings, day)]
    return max(sizeable, default=None)
