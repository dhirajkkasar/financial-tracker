"""Where a goal is heading with a monthly amount and an assumed yearly growth. Pure functions."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Literal, Optional

GoalStatus = Literal["REACHED", "ON_TRACK", "BEHIND"]


@dataclass(frozen=True)
class GoalProjection:
    projected: float                    # on the target date
    status: GoalStatus
    extra_monthly: Optional[float]      # what closes the gap; None when there is none, or no month left


def _months_between(start: date, end: date) -> int:
    return max(0, (end.year - start.year) * 12 + end.month - start.month - (end.day < start.day))


def project(
    current: float, monthly: float, return_pct: float, target: float, target_date: date, today: date,
) -> GoalProjection:
    months = _months_between(today, target_date)
    rate = (1 + return_pct / 100) ** (1 / 12) - 1
    growth = (1 + rate) ** months
    per_rupee = (growth - 1) / rate if rate else float(months)     # value of 1 added every month
    projected = current * growth + monthly * per_rupee
    if current >= target:
        return GoalProjection(projected, "REACHED", None)
    gap = target - projected
    if gap <= 0.005:
        return GoalProjection(projected, "ON_TRACK", None)
    return GoalProjection(projected, "BEHIND", gap / per_rupee if per_rupee else None)
