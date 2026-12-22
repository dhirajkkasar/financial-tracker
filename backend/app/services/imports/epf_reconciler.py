"""The EPF passbook is the authority for the months it covers.

Auto-fill (EPF_AUTOFILL_ON_STARTUP) repeats the last month's amounts. Where the passbook shows another amount
for the same month and share, its row takes the place of the stored one instead of being added beside it.
"""
from __future__ import annotations

from typing import Optional

from app.importers.base import ImportResult
from app.models.asset import AssetType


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
