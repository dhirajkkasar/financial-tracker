"""What Fidelity and IBKR files leave out: the exchange rates, and for Fidelity the ticker and share source.

Also whether a Fidelity holdings snapshot fits the sales on record.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Optional

from app.importers.base import ImportResult
from app.importers.fidelity_lots_importer import (
    OPEN_TXN_PREFIX, FidelityClosedLotsImporter, FidelityOpenLotsImporter,
)
from app.importers.ibkr_csv_importer import IBKRTradesImporter
from app.importers.paasa_importer import PaasaOrderImporter
from app.middleware.error_handler import ValidationError
from app.models.asset import AssetType
from app.services.sbi_rates import IMonthlyRates

_IMPORTERS = {c.source: c for c in (FidelityOpenLotsImporter, FidelityClosedLotsImporter, IBKRTradesImporter, PaasaOrderImporter)}
US_SOURCES = tuple(_IMPORTERS)
_FIDELITY_ID = re.compile(r"fidelity_(open|closed|sold)_")
_NOT_TICKERS = {"FW", "FWD", "RE", "CSV", "PDF", "RSU", "ESPP", "US", "USA", "USD", "INR", "NRI", "FY", "ID", "MY", "THE", "FOR", "LOT", "LOTS",
                "OPEN", "SOLD", "AND", "NEW", "FID", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "SEPT", "OCT", "NOV", "DEC"}
_SAME = 0.0001


@dataclass
class UsInputs:
    user_inputs: Optional[str]
    ticker: str = ""
    warnings: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def complete_inputs(source: str, content: bytes, user_inputs: Optional[str], rates: IMonthlyRates, uow,
                    member_id: Optional[int], subject: Optional[str] = None) -> UsInputs:
    """Fill in what was not given. Whatever was given wins. `subject` is that of the email, if there was one."""
    try:
        given = json.loads(user_inputs) if user_inputs else {}
    except ValueError:
        return UsInputs(user_inputs)                    # the importer says what is wrong with it
    fidelity = source not in ("ibkr", "paasa_order")
    typed = given.get("exchange_rates", {}) if fidelity and isinstance(given, dict) else given
    if not isinstance(typed, dict):
        return UsInputs(user_inputs)
    found = UsInputs(None)
    if fidelity:
        found.ticker = str(given.get("ticker") or "").upper().strip()
        held = _fidelity_rows(uow, member_id)
        if not found.ticker and subject is not None:
            found.ticker = _ticker(subject, held, _us_tickers(uow, member_id), found.warnings)
        if source == "fidelity_closed":
            stored = [t for t in held.get(found.ticker, []) if t.type.value in ("VEST", "BUY")]
            given["sources"] = {**_sources(content, stored), **(given.get("sources") or {})}
    needed = set(_IMPORTERS[source].extract_required_month_years(content)) - set(typed)
    filled = rates.for_months(needed)
    if filled:
        days = sorted(set(filled.values()))
        found.notes.append("SBI rate for USD: " + ", ".join(f"{day:%d %b %Y}: {rate:g}" for day, rate in days) + ".")
    typed = {**typed, **{month: rate for month, (_, rate) in filled.items()}}
    found.user_inputs = json.dumps({**given, "ticker": found.ticker, "exchange_rates": typed} if fidelity else typed)
    return found


def _us_assets(uow, member_id: Optional[int]) -> list:
    return uow.assets.list(asset_type=AssetType.STOCK_US, active=None, member_ids=[member_id] if member_id is not None else None)


def _us_tickers(uow, member_id: Optional[int]) -> set[str]:
    return {a.identifier for a in _us_assets(uow, member_id) if a.identifier}


def _fidelity_rows(uow, member_id: Optional[int]) -> dict[str, list]:
    found = {}
    for asset in _us_assets(uow, member_id):
        rows = [t for t in uow.transactions.list_by_asset(asset.id) if _FIDELITY_ID.match(t.txn_id)]
        if rows:
            found[asset.identifier] = rows
    return found


def _ticker(subject: str, fidelity: dict, held: set[str], warnings: list[str]) -> str:
    """The files do not say which share they are about."""
    named = {w for w in re.findall(r"\b[A-Z]{2,5}\b", subject)} - (_NOT_TICKERS - held)
    known = named & held
    if len(known) == 1:
        return known.pop()
    if len(named) == 1:
        [ticker] = named
        warnings.append(f"{ticker} is not held yet, so this would add it as a new holding.")
        return ticker
    if not named and len(fidelity) == 1:
        return next(iter(fidelity))
    raise ValidationError("The file does not say which share it is about. Send it again with the ticker in the subject.")


def _sources(content: bytes, stored: list) -> dict[str, str]:
    """Closed lots do not say how the shares were acquired. The tracker often knows."""
    by_day = {t.date.isoformat(): "RS" if t.type.value == "VEST" else "SP" for t in stored}
    days = FidelityClosedLotsImporter.acquisition_dates(content)
    if stored and set(by_day.values()) == {"RS"}:       # never anything but vests
        return {d: "RS" for d in days}
    return {d: by_day[d] for d in days if d in by_day}


# ── Fidelity snapshot ──────────────────────────────────────────────────────

def stale_open_lots(uow, result: ImportResult) -> list:
    """Lots of the last snapshot that the new one replaces or no longer has."""
    if result.source != "fidelity_open" or not result.all_txn_ids:
        return []
    keep = set(result.all_txn_ids)
    return [t for t in _fidelity_rows(uow, result.member_id).get(result.ticker, [])
            if t.txn_id.startswith(OPEN_TXN_PREFIX) and t.txn_id not in keep]


def _vests(rows) -> dict:
    """Which vest each lot is part of: acquisition date and cost per share. A sold portion is a lot of its own."""
    return {t.lot_id: (t.date, round((t.price_per_unit or 0) * 100)) for t in rows if t.type.value != "SELL" and t.lot_id}


def compare_lots(uow, result: ImportResult) -> None:
    """A lot may only shrink by what was sold from it since the last snapshot."""
    rows = _fidelity_rows(uow, result.member_id).get(result.ticker, [])
    vest = _vests(rows)
    if result.source == "fidelity_closed":
        new = {t.lot_id: (t.date, round((t.price_per_unit or 0) * 100)) for t in result.transactions if t.txn_type != "SELL"}
        last = {vest[t.lot_id]: t for t in rows if t.txn_id.startswith(OPEN_TXN_PREFIX) and t.lot_id in vest}
        sold = sum(t.units for t in result.transactions
                   if t.txn_type == "SELL" and new.get(t.lot_id) in last and t.date >= last[new[t.lot_id]].created_at.date())
        if sold:
            result.notes.append(f"{sold:g} {result.ticker} shares were sold since the last open lots file. "
                                "The holding is right once the new open lots file is imported too.")
        return
    lots: dict[str, list] = {}
    for t in stale_open_lots(uow, result):
        lots.setdefault(t.lot_id, []).append(t)
    for lot_id, old in lots.items():
        before = sum(t.units for t in old)
        after = sum(t.units for t in result.transactions if t.lot_id == lot_id)
        since = min(t.created_at for t in old).date()
        sold = sum(t.units for t in rows if t.type.value == "SELL" and vest.get(t.lot_id) == vest[lot_id] and t.date >= since)
        lot = f"The {result.ticker} lot of {old[0].date:%d %b %Y} goes from {before:g} to {after:g} shares"
        if abs(before - after - sold) <= _SAME:
            result.notes.append(f"{lot}, as {sold:g} were sold.")
        else:
            result.needs_another_file = True
            result.warnings.append(f"{lot}, but the tracker has {sold:g} sold since the last file. Send the closed lots file too.")
