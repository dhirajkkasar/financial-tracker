"""
Which stored NPS holding a statement's scheme belongs to.

Scheme names are reworded every few years and holdings are moved between plans (POP, DIRECT),
so neither the name nor the code identifies a holding for good. What stays the same is the
fund manager, the scheme letter and the tier.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Optional

from app.importers.base import ImportResult
from app.models.asset import AssetType

# PFRDA's scheme codes start with the fund manager's number. The code wins over the name.
_MANAGERS = {"SM001": "SBI", "SM002": "UTI", "SM003": "LIC", "SM005": "KOTAK", "SM007": "ICICI", "SM008": "HDFC",
             "SM010": "ADITYA", "SM011": "TATA", "SM012": "MAX", "SM013": "AXIS", "SM014": "DSP"}
_SAME_MANAGER = {"UTIPF": "UTI", "ABSLPF": "ADITYA", "BIRLA": "ADITYA"}


def scheme_key(name: str, identifier: Optional[str] = None) -> Optional[tuple[str, str, str]]:
    """(manager, scheme letter, tier), or None for a name without them."""
    text = re.sub(r"^NPS TRUST\s*-?\s*A/C\s*-?\s*", "", name.upper().strip())
    m = re.search(r"SCHEME\s+([A-Z])\b.*\bTIER\s*-?\s*(II|I|2|1)\b", text)
    if not m:
        return None
    first = text.split()[0]
    manager = _MANAGERS.get((identifier or "")[:5]) or _SAME_MANAGER.get(first, first)
    return manager, m[1], {"1": "I", "2": "II"}.get(m[2], m[2])


def plan(name: str) -> str:
    """The version of the scheme held. Names from before plans existed are today's POP."""
    m = re.search(r"\b(POP|DIRECT|GS)\s*$", name.upper())
    return m[1] if m else "POP"


def _row(day, kind: str, units: Optional[float]) -> tuple:
    return day, kind, round(units or 0.0, 4)


def drop_stored_rows(result: ImportResult, uow, member_id: Optional[int]) -> None:
    """Leave out rows already stored under an earlier scheme name (their IDs contain the name)."""
    stored: dict[tuple, Counter] = {}
    for asset in uow.assets.list(asset_type=AssetType.NPS, active=None,
                                 member_ids=[member_id] if member_id is not None else None):
        key = scheme_key(asset.name, asset.identifier)
        if key:
            stored.setdefault(key, Counter()).update(
                _row(t.date, t.type.value, t.units) for t in uow.transactions.list_by_asset(asset.id))
    new = []
    # Rows recognised by their ID have already used up their stored row.
    for t in result.recognised:
        stored.get(scheme_key(t.asset_name), Counter())[_row(t.date, t.txn_type, t.units)] -= 1
    for t in result.transactions:
        rows, row = stored.get(scheme_key(t.asset_name), Counter()), _row(t.date, t.txn_type, t.units)
        if rows[row] > 0:
            rows[row] -= 1
            result.duplicate_count += 1
        else:
            new.append(t)
    result.transactions = new
