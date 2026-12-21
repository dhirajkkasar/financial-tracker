"""Whether an FD advice is about a deposit already in the tracker, and where the two disagree."""
from __future__ import annotations

from typing import Optional

from app.importers.base import ImportResult, ParsedDeposit
from app.importers.fd_advice_importer import MATURITY_TOLERANCE
from app.models.asset import AssetType

_BANK_NAMES = {"HDFC": ("hdfc",), "SBI": ("sbi", "state bank of india"), "ICICI": ("icici",)}


def _could_be(asset, fd, deposit: ParsedDeposit) -> bool:
    if asset.identifier and asset.identifier.startswith(f"{deposit.bank}:") and asset.identifier != deposit.identifier:
        return False        # known to be another account
    return (fd.fd_type.value == "FD" and fd.bank.lower().startswith(_BANK_NAMES[deposit.bank])
            and fd.start_date == deposit.start_date)


def differences(fd, deposit: ParsedDeposit) -> list[str]:
    found = []
    if fd.maturity_date != deposit.maturity_date:
        found.append(f"maturity date {_show(fd.maturity_date)} → {_show(deposit.maturity_date)}")
    if abs(fd.interest_rate_pct - deposit.rate_pct) > 0.001:
        found.append(f"rate {fd.interest_rate_pct:g}% → {deposit.rate_pct:g}%")
    stored = (fd.maturity_amount or 0) / 100
    if abs(stored - deposit.maturity_inr) > MATURITY_TOLERANCE * deposit.maturity_inr:
        found.append(f"maturity amount ₹{stored:,.0f} → ₹{deposit.maturity_inr:,.0f}")
    return found


def _show(day) -> str:
    return f"{day.day} {day:%b %Y}"


def match_stored_deposit(result: ImportResult, uow, member_id: Optional[int]) -> None:
    """Point the advice at the stored FD, if there is one, so that no second one is created."""
    deposit = result.deposit
    matches = []
    for asset in uow.assets.list(asset_type=AssetType.FD, active=None, member_ids=[member_id] if member_id is not None else None):
        fd = uow.fd.get_by_asset_id(asset.id)
        if fd is not None and _could_be(asset, fd, deposit):
            matches.append((asset, fd))
    similar = matches
    matches = [m for m in similar if m[1].principal_amount == round(deposit.principal_inr * 100)]
    exact = [m for m in matches if m[0].identifier == deposit.identifier]
    matches = exact or matches
    if not matches:
        for asset, fd in similar:
            result.warnings.append(f"The tracker has “{asset.name}” from the same bank and day, but for ₹{fd.principal_amount / 100:,.0f} "
                                   f"instead of ₹{deposit.principal_inr:,.0f}. If it is the same FD, correct that one instead of importing this.")
        return
    result.duplicate_count += len(result.transactions)
    result.transactions = []
    if len(matches) > 1:
        result.warnings.append("This deposit matches more than one FD in the tracker, so nothing will be changed.")
        return
    asset, fd = matches[0]
    result.deposit_asset_id = asset.id
    changes = differences(fd, deposit)
    if changes:
        result.warnings.append(f"“{asset.name}” will be corrected to match the bank: {'; '.join(changes)}.")
