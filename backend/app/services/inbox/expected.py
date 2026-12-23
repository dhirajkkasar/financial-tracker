"""Statements that should have come by now.

Only sources that send one every month are expected, and only for a member who has received one before: CAMS, FD
advices, EPF and PPF come when something happens or when asked for. Statements arrive between about the 3rd and
the 20th, so 35 days without one means a month was missed.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Iterable, Optional

MONTHLY = {"cdsl", "mfcentral", "nps", "ibkr", "fidelity_open", "paasa"}
LATE_AFTER = timedelta(days=35)


def one_month_after(day: date) -> date:
    """The same day next month, or its last day when that is shorter."""
    first = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
    last = (first + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return min(first.replace(day=min(day.day, 28)) + timedelta(days=max(0, day.day - 28)), last)


def missing_statements(files: Iterable[tuple[Optional[int], Optional[str], Optional[datetime]]], now: datetime) -> list[dict]:
    last: dict[tuple[int, str], datetime] = {}
    for member_id, kind, received in files:
        if kind in MONTHLY and member_id is not None and received is not None:
            last[(member_id, kind)] = max(received, last.get((member_id, kind), received))
    return [{"member_id": m, "kind": k, "last_received": at}
            for (m, k), at in sorted(last.items()) if now - at > LATE_AFTER]
