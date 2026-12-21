"""
Deduplicator — pure, testable. Filters out transactions whose txn_id is
already in the database (or a provided set of known IDs).
"""
from __future__ import annotations

from dataclasses import replace
from typing import Protocol

from app.importers.base import ImportResult


class IDeduplicator(Protocol):
    def filter_duplicates(self, result: ImportResult) -> ImportResult: ...


class InMemoryDeduplicator:
    """
    Deduplicates against a pre-loaded set of known txn_ids.

    Use this in tests (inject the set of existing IDs directly).
    """

    def __init__(self, existing_txn_ids: set[str]):
        self._existing = existing_txn_ids

    def filter_duplicates(self, result: ImportResult) -> ImportResult:
        new_txns = []
        duplicate_count = 0
        seen: set[str] = set()
        for txn in result.transactions:
            # Skip DB-known duplicates and intra-file duplicates (same txn_id
            # twice in one file, e.g. overlapping statement periods).
            if txn.txn_id in self._existing or txn.txn_id in seen:
                duplicate_count += 1
            else:
                seen.add(txn.txn_id)
                new_txns.append(txn)
        warnings = list(result.warnings)
        if duplicate_count:
            warnings.append(f"{duplicate_count} duplicate transaction(s) skipped")
        dates = [t.date for t in result.transactions]
        return replace(     # keeps every other field, such as the PPF closing balance
            result,
            transactions=new_txns,
            warnings=warnings,
            duplicate_count=duplicate_count,
            recognised=[t for t in result.transactions if t.txn_id in self._existing],
            all_txn_ids=[t.txn_id for t in result.transactions],
            period_start=min(dates, default=None),
            period_end=max(dates, default=None),
        )


class DBDeduplicator:
    """
    Deduplicates against the real database transaction table.
    Used in production via ImportPipeline.
    """

    def __init__(self, txn_repo):
        self._txn_repo = txn_repo

    def filter_duplicates(self, result: ImportResult) -> ImportResult:
        existing_ids = {
            txn.txn_id
            for txn in result.transactions
            if self._txn_repo.get_by_txn_id(txn.txn_id) is not None
        }
        return InMemoryDeduplicator(existing_ids).filter_duplicates(result)
