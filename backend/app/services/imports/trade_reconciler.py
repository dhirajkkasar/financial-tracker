"""One trade under two numbers: a broker's files should agree on them, and if they ever do not, nothing may double."""
from __future__ import annotations

from typing import Optional

from app.importers.base import ImportResult

SOURCES = ("zerodha",)
_PRICE_TOLERANCE = 0.005


def warn_of_other_numbers(result: ImportResult, uow, member_id: Optional[int]) -> None:
    """Call after deduplication: a new trade that is equal to a stored one the file does not mention is doubtful."""
    in_file = set(result.all_txn_ids) | {t.former_txn_id for t in result.recognised}
    isins = {t.isin for t in result.transactions}
    stored = [(a.identifier, row) for a in uow.assets.list(active=None, member_ids=[member_id] if member_id is not None else None)
              if a.identifier in isins for row in uow.transactions.list_by_asset(a.id) if row.txn_id not in in_file]
    for t in result.transactions:
        if any(isin == t.isin and row.date == t.date and row.type.value == t.txn_type and row.units == t.units
               and abs((row.price_per_unit or 0) - t.price_per_unit) < _PRICE_TOLERANCE for isin, row in stored):
            result.warnings.append(f"{t.asset_name}: a trade of {t.units:g} units on {t.date:%d %b %Y} at the same price is already "
                                   "stored under another number. Saving this could count it twice.")
