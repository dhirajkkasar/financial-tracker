"""The EPF passbook is the authority for the months it covers.

Auto-fill (EPF_AUTOFILL_ON_STARTUP) repeats the last month's amounts. Where the passbook shows another amount
for the same month and share, its row takes the place of the stored one instead of being added beside it.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from app.engine.ppf_epf_engine import is_pension
from app.importers.base import ImportResult
from app.models.asset import AssetType

_TOLERANCE_INR = 1.0         # passbooks are in whole rupees


def balance_differences(result: ImportResult, uow, member_id: Optional[int]) -> list[str]:
    """Where the tracker, with this passbook imported, does not reach the balances printed on it."""
    printed = result.epf_closing
    if printed is None:
        return []
    epf = pension = 0.0
    year_start = date(printed.day.year - (printed.day.month < 4), 4, 1)
    for asset in uow.assets.list(asset_type=AssetType.EPF, active=None, member_ids=[member_id] if member_id is not None else None):
        if asset.identifier != printed.account:
            continue
        for row in uow.transactions.list_by_asset(asset.id):
            if row.date > printed.day:
                continue
            kind = row.type.value
            if kind == "INTEREST" and not printed.with_interest and row.date >= year_start:
                continue        # credited after this passbook was printed
            amount = row.amount_inr / 100 if kind == "INTEREST" else abs(row.amount_inr) / 100
            if kind in ("WITHDRAWAL", "TRANSFER"):
                amount = -amount
            if is_pension(row.notes):
                pension += amount
            else:
                epf += amount
    found = [f"{name}: on {printed.day:%d %b %Y} the tracker would have Rs {held:,.0f}, the passbook Rs {says:,.0f}"
             for name, held, says in (("EPF", epf, printed.epf_inr), ("EPF pension", pension, printed.pension_inr))
             if abs(held - says) > _TOLERANCE_INR]
    if found:
        found.append("If an earlier year is missing, forward the passbooks of the earlier years too.")
    return found


def replace_estimates(result: ImportResult, uow, member_id: Optional[int]) -> None:
    in_file = set(result.all_txn_ids) | {t.txn_id for t in result.transactions}
    assets = {a.identifier: a for a in uow.assets.list(asset_type=AssetType.EPF, active=None,
                                                       member_ids=[member_id] if member_id is not None else None)}
    stored: dict[tuple, list] = {}
    for asset in assets.values():
        for row in uow.transactions.list_by_asset(asset.id):
            if row.type.value == "CONTRIBUTION" and row.txn_id not in in_file:
                stored.setdefault((asset.identifier, row.date.year, row.date.month, row.notes), []).append(row)
    keep = []
    for parsed in result.transactions:
        rows = stored.get((parsed.asset_identifier, parsed.date.year, parsed.date.month, parsed.notes)) \
            if parsed.txn_type == "CONTRIBUTION" else None
        if rows:
            result.superseded.append((rows.pop(0).id, parsed))
            result.duplicate_count += 1
        else:
            keep.append(parsed)
    result.transactions = keep
