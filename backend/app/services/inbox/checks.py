"""Whether an import may be saved without asking. Pure functions over what a trial import showed."""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from app.engine.returns import UNIT_ADD_TYPES, UNIT_SUB_TYPES
from app.importers.base import DematHolding

_TOLERANCE = 0.001
SETTLEMENT_DAYS = 4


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


def units_near(transactions, day: date, printed: float, back: int = 0, ahead: int = 0) -> float:
    """Units on the day, or the printed number if the tracker has it within some days: sources date a trade differently."""
    held = [units_on(transactions, day + timedelta(days=n)) for n in range(-back, ahead + 1)]
    return next((h for h in held if abs(h - printed) <= _TOLERANCE), held[back])


@dataclass(frozen=True)
class Held:
    """A security in the tracker. `isin` may be out of date or something else entirely."""
    name: str
    isin: str
    transactions: list


def demat_differences(printed: list[DematHolding], held: list[Held]) -> list[str]:
    """Where the demat account and the tracker disagree on the number of units."""
    if not printed:
        return []
    day = printed[0].day
    units: dict[str, float] = {}
    for p in printed:
        units[p.isin] = units.get(p.isin, 0.0) + p.units
    names = {p.isin: re.split(r"\s*#", p.name)[0] for p in printed}
    left = list(held)
    found = []
    pairs = []
    for match in (lambda a, b: a == b, lambda a, b: a.startswith("INE") and a[:9] == b[:9]):   # a new face value changes only the end
        for isin in [i for i in units if i not in {p[0] for p in pairs}]:
            same = [h for h in left if match(isin, h.isin or "")]
            if same:
                pairs.append((isin, same))
                left = [h for h in left if h not in same]
    matched = dict(pairs)
    for isin, printed_units in units.items():
        if isin not in matched:
            found.append(f"{names[isin]} ({isin}): {printed_units:g} in the demat account, none in the tracker under this ISIN")
            continue
        same = matched[isin]
        # A trade reaches the demat account a few days after its date.
        tracker = units_near([t for h in same for t in h.transactions], day, printed_units, back=SETTLEMENT_DAYS)
        if abs(tracker - printed_units) > _TOLERANCE:
            found.append(f"{same[0].name}: {printed_units:g} in the demat account, {tracker:g} in the tracker")
    for h in left:
        tracker = units_near(h.transactions, day, 0.0, back=SETTLEMENT_DAYS)
        if tracker > _TOLERANCE and re.fullmatch(r"IN[A-Z0-9]{10}", h.isin or ""):
            found.append(f"{h.name}: none in the demat account, {tracker:g} in the tracker")
    return [f"{f}, on {day:%d %b %Y}. Import the tradebook if trades are missing." for f in found]


def account_differences(printed: list[DematHolding], held: list[Held]) -> list[str]:
    """Paasa's weekly holdings next to the Paasa trades in the tracker: a difference means an order email is missing."""
    day = printed[0].day
    found = []
    tracker = {h.isin: units_on(h.transactions, day) for h in held}
    for p in printed:
        units = tracker.pop(p.isin, 0.0)
        if abs(units - p.units) > _TOLERANCE:
            have = f"{units:g} from Paasa orders" if units > _TOLERANCE else "none from Paasa orders"
            found.append(f"{p.isin}: {p.units:g} in the Paasa account, {have} in the tracker")
    for ticker, units in tracker.items():
        if units > _TOLERANCE:
            found.append(f"{ticker}: none in the Paasa account, {units:g} from Paasa orders in the tracker")
    return [f"{f}, on {day:%d %b %Y}. Forward the missing order emails." for f in found]


def oversold(held: list[Held]) -> list[str]:
    found = []
    for h in held:
        units = units_on(h.transactions, date.max)
        if units < -_TOLERANCE:
            found.append(f"{h.name}: {-units:g} more units sold than bought, so an earlier purchase is missing. Import older files first.")
    return found
