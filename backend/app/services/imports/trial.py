"""What an import tried on a copy of the database showed: doubts, and things worth telling."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Optional

from app.importers.base import ImportResult
from app.models.asset import AssetType
from app.repositories.workspace import IWorkspace
from app.services.imports.cas_reconciler import MAX_DAYS_APART, SECONDARY
from app.services.imports.epf_reconciler import balance_differences
from app.services.imports.nps_reconciler import scheme_key
from app.importers.paasa_importer import PAASA_ID_PREFIX
from app.services.inbox.checks import (
    Balance, Held, account_differences, balance_problems, demat_differences, oversold, units_near, units_on,
)


@dataclass(frozen=True)
class Assessment:
    doubts: list[str]
    notes: list[str]
    balances_differ: bool
    changes: int


def assess(copy: IWorkspace, result: ImportResult, done, member_id: Optional[int]) -> Assessment:
    """`copy` already holds the import."""
    with copy.uow_factory() as uow:
        differ, notes = [], []
        if member_id is not None:
            differ = balance_problems(_balances(result, uow, member_id))
            if differ and result.source in SECONDARY:
                differ.append(_statement_needed(result, uow, member_id))
            differ += balance_differences(result, uow, member_id)
            notes = _demat_notes(result, uow, member_id)
            if result.account:          # a missing order email: wait, and try again once other files are saved
                differ, notes = notes, []
        changes = uow.import_batches.get(done.batch_id).changes
        missing = _missing_purchases(result, uow, member_id)
    return Assessment(result.warnings + differ + missing, result.notes + notes,
                      bool(differ or missing or result.needs_another_file), changes)


def _missing_purchases(result: ImportResult, uow, member_id: Optional[int]) -> list[str]:
    if result.source in ("cas", *SECONDARY, "nps"):         # their closing units are compared
        return []
    touched = {t.asset_identifier for t in result.transactions if t.units}
    assets = uow.assets.list(active=None, member_ids=[member_id] if member_id is not None else None)
    return oversold([Held(a.name, a.identifier, uow.transactions.list_by_asset(a.id)) for a in assets if a.identifier in touched])


def _balances(result: ImportResult, uow, member_id: int) -> list[Balance]:
    """Printed closing units next to the tracker's, per holding. A holding can have several folios or plans."""
    if result.source in ("cas", *SECONDARY):
        kind = AssetType.MF
        printed = [(s.isin, s.asset_name, max(s.date, result.period_end or s.date), s.closing_units) for s in result.snapshots]
        def key(asset): return asset.identifier
    elif result.source == "nps":
        kind = AssetType.NPS
        printed = [(scheme_key(c.name) or c.name, c.name, c.day, c.units) for c in result.closing_units]
        def key(asset): return scheme_key(asset.name, asset.identifier) or asset.name
    else:
        return []
    assets = {key(a): a for a in uow.assets.list(asset_type=kind, active=None, member_ids=[member_id])}
    grouped: dict = {}
    for k, name, day, units in printed:
        grouped.setdefault(k, []).append((name, day, units))
    found = []
    for k, parts in grouped.items():
        day = max(p[1] for p in parts)
        total = sum(p[2] for p in parts)
        rows = uow.transactions.list_by_asset(assets[k].id) if k in assets else []
        # A purchase near the end of a month can be in the next month's CDSL statement.
        held = units_near(rows, day, total, MAX_DAYS_APART, MAX_DAYS_APART) if result.source in SECONDARY else units_on(rows, day)
        found.append(Balance(parts[-1][0], day, total, held))
    return found


def _statement_needed(result: ImportResult, uow, member_id: int) -> str:
    """Which CAMS statement would fill the gap: from the last balance on record to the end of this one."""
    end = max(s.date for s in result.snapshots)
    isins = {s.isin for s in result.snapshots}
    known = [uow.cas_snapshots.get_latest_by_asset_id(a.id, before=result.statement_start)
             for a in uow.assets.list(asset_type=AssetType.MF, active=None, member_ids=[member_id]) if a.identifier in isins]
    dates = [s.date for s in known if s is not None]
    start = f"from {max(dates) + timedelta(days=1):%d %b %Y}" if dates else "from your first investment"
    return f"If a month is missing, request a CAMS statement {start} to {end:%d %b %Y}."


def _demat_notes(result: ImportResult, uow, member_id: int) -> list[str]:
    if result.account:
        assets = uow.assets.list(asset_type=AssetType.STOCK_US, active=None, member_ids=[member_id])
        return account_differences(result.account, [Held(a.name, a.identifier, [t for t in uow.transactions.list_by_asset(a.id)
                                                                                if t.txn_id.startswith(PAASA_ID_PREFIX)]) for a in assets])
    if not result.demat:
        return []
    assets = [a for kind in (AssetType.STOCK_IN, AssetType.GOLD, AssetType.SGB)
              for a in uow.assets.list(asset_type=kind, active=None, member_ids=[member_id])]
    return demat_differences(result.demat, [Held(a.name, a.identifier, uow.transactions.list_by_asset(a.id)) for a in assets])
