"""Whether an import may be saved without asking. Pure functions over what a trial import showed."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from app.engine.returns import UNIT_ADD_TYPES, UNIT_SUB_TYPES

_TOLERANCE = 0.001


@dataclass(frozen=True)
class Balance:
    """Units of one holding on a day: as printed, and as the tracker has them after the import."""
    name: str
    day: date
    printed: float
    tracker: float


def balance_problems(balances: list[Balance]) -> list[str]:
    return [f"{b.name}: on {b.day:%d %b %Y} the tracker would have {b.tracker:.4f} units, the statement {b.printed:.4f}"
            for b in balances if abs(b.tracker - b.printed) > _TOLERANCE]


def units_on(transactions, day: date) -> float:
    total = 0.0
    for t in transactions:
        if t.date <= day and t.units:
            kind = t.type.value if hasattr(t.type, "value") else t.type
            total += t.units if kind in UNIT_ADD_TYPES else -t.units if kind in UNIT_SUB_TYPES else 0.0
    return total
