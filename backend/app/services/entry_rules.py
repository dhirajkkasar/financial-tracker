"""Which data may be typed in or uploaded by hand.

What a statement covers is only imported from the statement, and by email once the mailbox is set
up, where every file is tried and checked first. The rest may be entered after the risk was shown.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable, Literal, Optional

from app.middleware.error_handler import ConfirmationNeeded, ForbiddenError
from app.models.asset import AssetType
from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.services.inbox.identify import IMPORTABLE

_STATEMENT = {
    AssetType.STOCK_IN: "the Zerodha tradebook",
    AssetType.STOCK_US: "the Fidelity or IBKR file",
    AssetType.RSU: "the Fidelity lots files",
    AssetType.MF: "the CDSL or CAMS statement",
    AssetType.NPS: "the NPS statement",
    AssetType.EPF: "the EPF passbook",
    AssetType.PPF: "the PPF statement",
}
_FD_READERS = re.compile(r"\b(hdfc|icici|sbi|state bank of india)\b", re.I)
# A USD/INR rate for each month has to be typed in, which an email cannot carry.
_NEEDS_RATES = {"fidelity_open", "fidelity_closed", "ibkr"}
_RISK = {
    AssetType.FD: "a wrong amount, rate or date changes its value and tax until maturity",
    AssetType.RD: "a wrong installment, rate or date changes its value and tax until maturity",
    AssetType.REAL_ESTATE: "the value is only as good as your estimate, and it is a large part of total wealth",
    AssetType.GOLD: "a purchase entered twice, or in the wrong unit, is not noticed",
    AssetType.SGB: "without the bond's ISIN it cannot be compared with the demat account either",
}


@dataclass(frozen=True)
class Rule:
    status: Literal["open", "confirm", "blocked"]
    message: str = ""


_OPEN = Rule("open")


class EntryRules:
    def __init__(self, uow_factory: IUnitOfWorkFactory, mailbox_ready: Callable[[], bool], off: bool = False):
        self._uow_factory = uow_factory
        self._mailbox_ready = mailbox_ready
        self._off = off         # for repairing data by hand

    def typed(self, asset_type: AssetType, identifier: Optional[str] = None, bank: Optional[str] = None) -> Rule:
        if self._off:
            return _OPEN
        source = _STATEMENT.get(asset_type)
        if asset_type == AssetType.GOLD and re.fullmatch(r"IN[A-Z0-9]{10}", identifier or ""):
            source = _STATEMENT[AssetType.STOCK_IN]     # a gold ETF
        if asset_type == AssetType.FD and _FD_READERS.search(bank or ""):
            source = "the bank's deposit advice"
        if source:
            how = "Email" if self._mailbox_ready() else "Import"
            return Rule("blocked", f"This is not typed in, because a statement has it. {how} {source} instead.")
        return Rule("confirm", "Nothing checks what you type here against a statement: "
                               f"{_RISK.get(asset_type, 'a mistake stays until you notice it')}.")

    def uploaded(self, source: str) -> Rule:
        if self._off or source in _NEEDS_RATES or source not in IMPORTABLE or not self._mailbox_ready():
            return _OPEN
        return Rule("blocked", "The statements mailbox imports this kind of file. Email it there, then run: fintrack inbox check")

    # ── enforcement ────────────────────────────────────────────────────────

    def allow_new(self, asset_type: AssetType, confirmed: bool, identifier: Optional[str] = None) -> None:
        self._enforce(self.typed(asset_type, identifier), confirmed)

    def allow_change(self, asset_id: int, confirmed: bool, bank: Optional[str] = None) -> None:
        """Before changing anything of an asset. A missing one is for the caller to report."""
        if self._off:
            return
        with self._uow_factory() as uow:
            asset = uow.assets.get_by_id(asset_id)
            rule = self.typed(asset.asset_type, asset.identifier, bank) if asset else _OPEN
        self._enforce(rule, confirmed)

    def allow_upload(self, source: str) -> None:
        self._enforce(self.uploaded(source), True)

    @staticmethod
    def _enforce(rule: Rule, confirmed: bool) -> None:
        if rule.status == "blocked":
            raise ForbiddenError(rule.message)
        if rule.status == "confirm" and not confirmed:
            raise ConfirmationNeeded(rule.message)
