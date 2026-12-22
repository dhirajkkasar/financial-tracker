"""Fixed deposit advices from HDFC, ICICI and SBI: one PDF, one deposit."""
from __future__ import annotations

import hashlib
import io
import re
from abc import abstractmethod
from datetime import date, datetime
from typing import ClassVar, Optional

import pdfplumber

from app.engine.fd_engine import compute_fd_maturity
from app.importers.base import BaseImporter, ImportResult, ParsedDeposit, ParsedTransaction
from app.importers.registry import register_importer

# Banks round and count days a little differently, so an exact match cannot be expected.
MATURITY_TOLERANCE = 0.001


def _amount(text: str) -> float:
    return float(text.replace(",", ""))


def _day(text: str) -> date:
    return datetime.strptime(text.replace("-", "/"), "%d/%m/%Y").date()


class _PaysOutInterest(ValueError):
    pass


class _FDAdviceImporter(BaseImporter):
    asset_type: ClassVar[str] = "FD"
    format: ClassVar[str] = "pdf"
    bank: ClassVar[str]

    def __init__(self, filename: str = "", **_):
        self._filename = filename

    @abstractmethod
    def read(self, text: str) -> Optional[ParsedDeposit]:
        """The deposit, or None when the layout is not the one known. May raise _PaysOutInterest."""

    def parse(self, file_bytes: bytes) -> ImportResult:
        result = ImportResult(source=self.source)
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                deposit = self.read("\n".join(page.extract_text() or "" for page in pdf.pages))
            if deposit and deposit.maturity_inr <= deposit.principal_inr:
                raise _PaysOutInterest
        except _PaysOutInterest:
            result.errors.append("This deposit pays out interest along the way, which is not supported yet.")
            return result
        except Exception:       # damaged, locked, or a value that is not a date or number
            deposit = None
        if deposit is None:
            result.errors.append(f"The layout of this {self.bank} FD advice was not recognised.")
            return result

        result.deposit = deposit
        years = (deposit.maturity_date - deposit.start_date).days / 365.0
        expected = compute_fd_maturity(deposit.principal_inr, deposit.rate_pct, deposit.compounding, years)
        if abs(expected - deposit.maturity_inr) > MATURITY_TOLERANCE * expected:
            result.warnings.append(f"The printed maturity amount ₹{deposit.maturity_inr:,.2f} does not fit the rate and dates, "
                                   f"which give about ₹{expected:,.0f}.")
        key = f"{self.bank}|{deposit.account}|{deposit.start_date}|{round(deposit.principal_inr * 100)}"
        result.transactions.append(ParsedTransaction(
            source=self.source,
            asset_name=f"{self.bank} FD {deposit.account[-4:]} ({deposit.start_date:%d %b %Y})",
            asset_identifier=deposit.identifier,
            asset_type="FD",
            txn_type="CONTRIBUTION",
            date=deposit.start_date,
            amount_inr=-deposit.principal_inr,
            txn_id=f"fd_{hashlib.sha256(key.encode()).hexdigest()}",
        ))
        return result


@register_importer
class SBIFDImporter(_FDAdviceImporter):
    source: ClassVar[str] = "sbi_fd"
    bank: ClassVar[str] = "SBI"

    # The table's cells wrap, so the amounts are on the line below the dates.
    _ROW = re.compile(r"^(\d{11,17}) .*?([\d.]+)% INR (\d\d/\d\d/\d{4}) (\d\d/\d\d/\d{4}) INR\n"
                      r".*?([\d,]+\.\d\d) ([\d,]+\.\d\d)$", re.M)

    def read(self, text: str) -> Optional[ParsedDeposit]:
        m = self._ROW.search(text)
        if not m:
            return None
        if not re.search(r"e-Special Term Deposit Advice", text, re.I):
            raise _PaysOutInterest
        return ParsedDeposit(bank=self.bank, account=m[1].lstrip("0"), principal_inr=_amount(m[5]), rate_pct=float(m[2]),
                             start_date=_day(m[3]), maturity_date=_day(m[4]), maturity_inr=_amount(m[6]))


@register_importer
class ICICIFDImporter(_FDAdviceImporter):
    source: ClassVar[str] = "icici_fd"
    bank: ClassVar[str] = "ICICI"

    def read(self, text: str) -> Optional[ParsedDeposit]:
        def field(pattern: str) -> Optional[str]:
            m = re.search(pattern, text)
            return m[1] if m else None

        plan = field(r"Deposit Type : (.+)")
        found = [field(p) for p in (
            r"Account No\. : (\d+)", r"Principal Amount : \D{0,3}([\d,]+\.\d\d)", r"Rate of Interest : ([\d.]+) ?%",
            r"Value Date : (\d\d-\d\d-\d{4})", r"Maturity Date : (\d\d-\d\d-\d{4})", r"Maturity Amount\*? : \D{0,3}([\d,]+\.\d\d)")]
        if plan is None or None in found:
            return None
        if "cumulative" not in plan.lower() or "non" in plan.lower():
            raise _PaysOutInterest
        account, principal, rate, start, end, maturity = found
        return ParsedDeposit(bank=self.bank, account=account, principal_inr=_amount(principal), rate_pct=float(rate),
                             start_date=_day(start), maturity_date=_day(end), maturity_inr=_amount(maturity))


@register_importer
class HDFCFDImporter(_FDAdviceImporter):
    source: ClassVar[str] = "hdfc_fd"
    bank: ClassVar[str] = "HDFC"

    _ROW = re.compile(r"^([\d,]+\.\d\d) (\d\d ?[A-Za-z]{3} ?\d{4}) .*? ([\d.]+) (\d\d ?[A-Za-z]{3} ?\d{4}) ([\d,]+\.\d\d)$", re.M)

    def read(self, text: str) -> Optional[ParsedDeposit]:
        m = self._ROW.search(text)
        account = re.search(r"Deposit ?Account(?: ?Number)? (\d+)", text)
        kind = re.search(r"Deposit Type (.+)", text)        # one of the layouts does not print it
        if not (m and account):
            return None
        if kind and "REINVEST" not in kind[1].upper():
            raise _PaysOutInterest
        start, end = (datetime.strptime(m[i].replace(" ", ""), "%d%b%Y").date() for i in (2, 4))
        return ParsedDeposit(bank=self.bank, account=account[1], principal_inr=_amount(m[1]), rate_pct=float(m[3]),
                             start_date=start, maturity_date=end, maturity_inr=_amount(m[5]))
