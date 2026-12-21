"""
Matches a parsed CAS statement against what is already stored for one member.

The deduplicator recognises rows by txn_id. Rows stored before CAS_ID_PREFIX existed have
IDs that depended on the statement's wording and cannot be recomputed, so they are matched
here on content instead: same date, units and amount. Each stored row matches at most one
statement row, so two equal purchases on one day stay two.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from app.importers.base import ImportResult, ParsedTransaction
from app.importers.cas_importer import CAS_ID_PREFIX, face_value_ratio
from app.middleware.error_handler import ValidationError
from app.models.asset import AssetType


def keep_members_rows(result: ImportResult, pan: Optional[str]) -> None:
    """Drop folios held by someone else; refuse a statement that is entirely someone else's."""
    if not pan:
        return
    def mine(row) -> bool:
        return row.holder_pan is None or row.holder_pan == pan

    transactions = [t for t in result.transactions if mine(t)]
    snapshots = [s for s in result.snapshots if mine(s)]
    if result.snapshots and not snapshots:
        raise ValidationError("This statement belongs to a different PAN than the selected member.")
    dropped = len(result.transactions) - len(transactions)
    if dropped:
        result.warnings.append(f"{dropped} transaction(s) belong to another PAN and were left out.")
    result.transactions, result.snapshots = transactions, snapshots


def split_events(transactions) -> set[tuple[date, float]]:
    """(date, new units per old unit) of face-value changes among parsed or stored rows."""
    events = set()
    for t in transactions:
        kind = t.type.value if hasattr(t, "type") else t.txn_type
        if kind == "SPLIT":
            ratio = face_value_ratio(t.notes or "")
            if ratio:
                events.add((t.date, ratio))
    return events


def unit_factor(on: date, events: set[tuple[date, float]]) -> float:
    """What units bought on a date must be multiplied by to be in today's units."""
    factor = 1.0
    for day, ratio in events:
        if on < day:
            factor *= ratio
    return factor


def match_stored_rows(result: ImportResult, uow, member_id: Optional[int]) -> None:
    """Move rows already stored under an old ID from `transactions` to `superseded`."""
    assets = uow.assets.list(asset_type=AssetType.MF, active=None,
                             member_ids=[member_id] if member_id is not None else None)
    pool = []
    events_by_isin: dict[str, set] = {}
    for asset in assets:
        stored = uow.transactions.list_by_asset(asset.id)
        events_by_isin.setdefault(asset.identifier, set()).update(split_events(stored))
        pool += [(asset, t) for t in stored
                 if t.txn_id.startswith("cas_") and not t.txn_id.startswith(CAS_ID_PREFIX)]
    if not pool:
        return
    for t in result.transactions:
        events_by_isin.setdefault(t.isin, set()).update(split_events([t]))

    by_date: dict[date, list] = {}
    for entry in pool:
        by_date.setdefault(entry[1].date, []).append(entry)

    new = []
    for parsed in result.transactions:
        candidates = by_date.get(parsed.date, [])
        factor = unit_factor(parsed.date, events_by_isin.get(parsed.isin, set()))
        matches = [e for e in candidates if _same_row(parsed, e[1], factor)]
        if not matches:
            new.append(parsed)
            continue
        best = next((e for e in matches if e[0].identifier == parsed.isin), matches[0])
        candidates.remove(best)
        result.superseded.append((best[1].id, parsed))
    result.transactions = new
    result.duplicate_count += len(result.superseded)


def _same_row(parsed: ParsedTransaction, stored, factor: float) -> bool:
    if (parsed.txn_type == "SPLIT") != (stored.type.value == "SPLIT"):
        return False
    if parsed.txn_type == "SPLIT":
        return (stored.notes or "")[:9].upper() == (parsed.notes or "")[:9].upper()   # "Switch In" / "Switch Ou"
    if parsed.txn_type == "DIVIDEND" and parsed.units is None and parsed.stated_units:
        return stored.type.value == "DIVIDEND" and abs(stored.amount_inr) == round(parsed.stated_amount_inr * 100)
    if abs(abs(stored.amount_inr) - round(parsed.stated_amount_inr * 100)) > 1:   # old rows truncated paise
        return False
    units = stored.units or 0.0
    return any(abs(units - parsed.stated_units * f) < 0.0015 * f for f in {1.0, factor})
