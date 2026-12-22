"""
Matches a parsed CAS statement, from CAMS or CDSL, against what is already stored for one member.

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
from app.importers.cdsl_importer import CDSL_ID_PREFIX
from app.importers.mfcentral_importer import MFC_ID_PREFIX
from app.middleware.error_handler import ValidationError
from app.models.asset import AssetType

# CDSL can date a purchase some days after CAMS does.
MAX_DAYS_APART = 7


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


# Statements whose dates can be some days off: CAMS corrects their rows, they never correct a row.
SECONDARY = {"cdsl": CDSL_ID_PREFIX, "mfcentral": MFC_ID_PREFIX}


def match_stored_rows(result: ImportResult, uow, member_id: Optional[int]) -> None:
    """Leave out rows that are stored already, though under another ID.

    A CAMS statement corrects what it finds (`superseded`): rows from earlier versions on the same
    day, and rows a CDSL statement brought, whose dates can be some days off. A CDSL statement
    corrects nothing; its rows that came from elsewhere are dropped.
    """
    assets = uow.assets.list(asset_type=AssetType.MF, active=None,
                             member_ids=[member_id] if member_id is not None else None)
    stored: list[tuple] = []
    events: dict[str, set] = {}
    for asset in assets:
        rows = uow.transactions.list_by_asset(asset.id)
        events.setdefault(asset.identifier, set()).update(split_events(rows))
        stored += [(asset, t) for t in rows]
    for t in result.transactions:
        events.setdefault(t.isin, set()).update(split_events([t]))

    if result.source in SECONDARY:
        own = SECONDARY[result.source]
        matched = _match_nearby(result, [e for e in stored if not e[1].txn_id.startswith(own)], events)
        result.duplicate_count += len(matched)
        return
    old = [e for e in stored if e[1].txn_id.startswith("cas_") and not e[1].txn_id.startswith(CAS_ID_PREFIX)]
    result.superseded += _match_same_day(result, old, events)
    result.superseded += _match_nearby(result, [e for e in stored if e[1].txn_id.startswith(tuple(SECONDARY.values()))], events)
    result.duplicate_count += len(result.superseded)


def _match_same_day(result: ImportResult, pool: list[tuple], events: dict[str, set]) -> list[tuple[int, ParsedTransaction]]:
    by_date: dict[date, list] = {}
    for entry in pool:
        by_date.setdefault(entry[1].date, []).append(entry)
    new, found = [], []
    for parsed in result.transactions:
        candidates = by_date.get(parsed.date, [])
        factor = unit_factor(parsed.date, events.get(parsed.isin, set()))
        matches = [e for e in candidates if _same_row(parsed, e[1], factor)]
        if not matches:
            new.append(parsed)
            continue
        best = next((e for e in matches if e[0].identifier == parsed.isin), matches[0])
        candidates.remove(best)
        found.append((best[1].id, parsed))
    result.transactions = new
    return found


def _match_nearby(result: ImportResult, pool: list[tuple], events: dict[str, set]) -> list[tuple[int, ParsedTransaction]]:
    """Pair rows of the same fund, units and amount at most MAX_DAYS_APART days apart, nearest first."""
    pairs = []
    for i, parsed in enumerate(result.transactions):
        factor = unit_factor(parsed.date, events.get(parsed.isin, set()))
        for asset, row in pool:
            days = abs((row.date - parsed.date).days)
            if (days <= MAX_DAYS_APART and _same_fund(parsed, asset) and (row.amount_inr > 0) == (parsed.amount_inr > 0)
                    and _same_row(parsed, row, factor)):
                pairs.append((days, i, row))
    pairs.sort(key=lambda p: (p[0], p[1], p[2].id))
    taken: dict[int, object] = {}
    used: set[int] = set()
    for days, i, row in pairs:
        if i in taken or row.id in used:
            continue
        parsed = result.transactions[i]
        if any(d == days and k not in taken and r.id not in used
               and ((k == i and r.date != row.date) or (r.id == row.id and result.transactions[k].date != parsed.date))
               for d, k, r in pairs):
            result.warnings.append(f"{parsed.asset_name}: the row of {parsed.date:%d %b %Y} for {parsed.stated_units:g} units "
                                   "fits more than one in the tracker equally well.")
        taken[i] = row
        used.add(row.id)
    found = [(row.id, result.transactions[i]) for i, row in taken.items()]
    result.transactions = [t for i, t in enumerate(result.transactions) if i not in taken]
    return found


def _same_fund(parsed: ParsedTransaction, asset) -> bool:
    return (asset.identifier == parsed.isin or asset.name == parsed.asset_name
            or bool(parsed.mfapi_scheme_code) and asset.mfapi_scheme_code == parsed.mfapi_scheme_code)


def _same_row(parsed: ParsedTransaction, stored, factor: float) -> bool:
    if (parsed.txn_type == "SPLIT") != (stored.type.value == "SPLIT"):
        return False
    if parsed.txn_type == "SPLIT":
        return (stored.notes or "")[:9].upper() == (parsed.notes or "")[:9].upper()   # "Switch In" / "Switch Ou"
    paise = round(parsed.stated_amount_inr * 100)
    # Old rows truncated paise. Some statements count the stamp duty (0.005%) in the amount, others not.
    near = abs(abs(stored.amount_inr) - paise) <= 1 + int(paise * 0.00005 + 0.999)
    if parsed.txn_type == "DIVIDEND" and parsed.units is None and parsed.stated_units:
        return stored.type.value == "DIVIDEND" and near
    if not near:
        return False
    units = stored.units or 0.0
    return any(abs(units - parsed.stated_units * f) < 0.0015 * f for f in {1.0, factor})
