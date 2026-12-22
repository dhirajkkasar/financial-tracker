"""CDSL consolidated account statement (PDF, monthly).

Mutual fund rows are imported by the CAMS statement's rules. Demat balances are only read, for
comparison: the statement has no trade prices. The page text mixes two languages letter by
letter, so everything but the period and the PAN comes from the tables.
"""
from __future__ import annotations

import io
import re
from collections import Counter
from datetime import date, datetime
from typing import Optional

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from app.importers.base import DematHolding, ImportResult, ParsedFundSnapshot
from app.importers.cas_importer import CAS_ID_PREFIX, CASImporter, _Scheme
from app.importers.registry import register_importer

CDSL_ID_PREFIX = "cdsl_v1_"
_UNIT_TOLERANCE = 0.002
_ISIN = re.compile(r"IN[A-Z0-9]{10}")
_COLUMNS = 9
_REDUCES = re.compile(r"REDEMPTION|REDEEM|WITHDRAWAL|(SWITCH|SHIFT|TRANSFER)[\s-]*OUT", re.I)
# The only rows seen in a real statement so far. Others are read, but the file waits for the user.
_PURCHASE = re.compile(r"^(SYS\w*\s+)?(PURCHASE|INVESTMENT|SIP)\b(?!.*(REINVEST|REVERS|REJECT|SEGREGAT|BONUS))", re.I)


def _clean(cell: Optional[str]) -> str:
    return " ".join((cell or "").split())


def _number(text: str) -> float:
    try:
        value = float(re.sub(r"[(),\s]", "", text) or 0)
    except ValueError:
        return 0.0
    return -abs(value) if text.startswith("(") else value


def _day(text: str) -> Optional[date]:
    try:
        return datetime.strptime(text, "%d-%m-%Y").date()
    except ValueError:
        return None


class _Section:
    """The transactions of one fund in one folio."""

    def __init__(self, isin: str):
        self.isin = isin
        self.opening = 0.0
        self.closing: Optional[float] = None
        self.rows: list[list[str]] = []


class _Tables:
    def __init__(self):
        self.sections: list[_Section] = []
        self.funds: list[list[str]] = []        # the closing list of funds
        self.demat: list[list[str]] = []
        self.fund_total: Optional[float] = None
        self.demat_total: Optional[float] = None

    def add(self, table: list[list[Optional[str]]]) -> None:
        # Rows are told apart by content: a table that runs on to the next page has no heading there.
        for r in ([_clean(c) for c in row] for row in table):
            heading = re.match(rf"ISIN\s*:\s*({_ISIN.pattern})\b", r[0])
            value = re.search(r"Portfolio Value\D*([\d,]+\.\d+) as on", r[0])
            if heading:
                self.sections.append(_Section(heading.group(1)))
            elif value:
                self.demat_total = (self.demat_total or 0.0) + _number(value.group(1))
            elif len(r) != _COLUMNS:
                continue
            elif _ISIN.fullmatch(r[0]):
                self.demat.append(r)
            elif _ISIN.fullmatch(r[1]):
                self.funds.append(r)
            elif r[0] == "Grand Total":
                self.fund_total = _number(r[6])
            elif self.sections:
                section = self.sections[-1]
                if r[1] == "Opening Balance":
                    section.opening = _number(r[5])
                elif r[1] == "Closing Balance":
                    section.closing = _number(r[5])
                elif _day(r[0]):
                    section.rows.append(r)


@register_importer
class CDSLImporter(CASImporter):
    source = "cdsl"
    asset_type = "MF"
    format = "pdf"
    LABEL = "CDSL statement"
    ID_PREFIX = CDSL_ID_PREFIX
    ACCEPTED = _PURCHASE        # rows of a kind seen in a real statement

    def parse(self, file_bytes: bytes, filename: str = "") -> ImportResult:
        result = ImportResult(source=self.source)
        tables, texts = _Tables(), []
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                for page in pdf.pages:
                    texts.append(page.extract_text() or "")
                    for table in page.extract_tables():
                        tables.add(table)
        except PdfminerException:
            result.errors.append("This PDF could not be opened. If it needs a password, email it to the statements mailbox, "
                                 "which knows the passwords, or remove the password first.")
            return result

        text = "\n".join(texts)
        # A line in the second language can come between the two dates.
        period = re.search(r"PERIOD FROM (\d{2}-\d{2}-\d{4})[\s\S]{0,400}?\bTO (\d{2}-\d{2}-\d{4})", text)
        end = _day(period.group(2)) if period else None
        if end is None or not (tables.funds or tables.sections or tables.demat):
            result.errors.append("The layout of this CDSL statement was not recognised.")
            return result
        result.statement_start = _day(period.group(1))
        pans = sorted(set(re.findall(r"\bPAN\s*:\s*([A-Z]{5}\d{4}[A-Z])\b", text)))
        if len(pans) > 1:
            result.warnings.append("The statement covers more than one PAN, so whose funds these are is not certain.")

        self._check_totals(tables, result)
        result.demat = [DematHolding(isin=r[0], name=r[1], day=end, units=_number(r[2])) for r in tables.demat]
        self._read_funds(tables, end, pans[0] if pans else None, result)
        return result

    @staticmethod
    def _check_totals(tables: _Tables, result: ImportResult) -> None:
        for what, rows, column, total in (("mutual funds", tables.funds, 6, tables.fund_total),
                                          ("demat holdings", tables.demat, 8, tables.demat_total)):
            if (rows or total) and abs(sum(_number(r[column]) for r in rows) - (total or 0.0)) > 0.05:
                result.warnings.append(f"The {what} do not add up to their printed total, so some may be missing.")

    def _read_funds(self, tables: _Tables, end: date, pan: Optional[str], result: ImportResult) -> None:
        names = {r[1]: self.SCHEME_PREFIX_PATTERN.sub("", re.sub(r"^([A-Z0-9]{2,10}) - ", r"\1-", r[0])) for r in tables.funds}
        for r in tables.funds:
            result.snapshots.append(ParsedFundSnapshot(
                isin=r[1], asset_name=names[r[1]], date=end, closing_units=_number(r[3]), nav_price_inr=_number(r[4]),
                market_value_inr=_number(r[6]), total_cost_inr=_number(r[5]), holder_pan=pan))

        seen: Counter = Counter()
        unmatched = [(r[1], re.sub(r"\s", "", r[2]), _number(r[3])) for r in tables.funds]
        for section in tables.sections:
            name = names.get(section.isin, section.isin)
            closing = section.closing or 0.0
            held = next((u for u in unmatched if u[0] == section.isin and abs(u[2] - closing) < _UNIT_TOLERANCE), None)
            if held:
                unmatched.remove(held)
            elif closing > _UNIT_TOLERANCE:
                result.warnings.append(f"{name}: its transactions end at {closing:g} units, which the holdings list does not show.")
            else:                               # sold completely, so no longer in the holdings list
                result.snapshots.append(ParsedFundSnapshot(
                    isin=section.isin, asset_name=name, date=end, closing_units=0.0, nav_price_inr=0.0,
                    market_value_inr=0.0, total_cost_inr=0.0, holder_pan=pan))
            scheme = _Scheme(held[1] if held else "", pan)
            scheme.isin, scheme.name = section.isin, name
            self._read_rows(section, scheme, seen, result)

    @staticmethod
    def _date(text: str) -> date:
        return _day(text)

    def _read_rows(self, section: _Section, scheme: _Scheme, seen: Counter, result: ImportResult) -> None:
        units_after = section.opening
        for day, words, amount, _nav, price, units, _stamp, income, capital in section.rows:
            day = self._date(day)
            paid, moved = _number(amount), _number(units)
            if moved > 0 and _REDUCES.search(words) and not self._is_reinvestment(words):
                paid, moved = -abs(paid), -moved
            units_after += moved
            if not self.ACCEPTED.match(words) or moved <= 0 or paid <= 0 or _number(income) or _number(capital):
                result.warnings.append(f"{scheme.name}: \"{words}\" on {day:%d %b %Y} is a kind of row not seen in a "
                                       f"{self.LABEL} before. Check it before saving.")
            kind = self._map_transaction_type(words, moved, paid)
            for txn in self._build(scheme, day, kind, words, paid, moved, _number(price) or None):
                txn.source = self.source
                txn.txn_id = self._txn_id(scheme.folio, txn, seen).replace(CAS_ID_PREFIX, self.ID_PREFIX, 1)
                result.transactions.append(txn)
        if section.closing is None or abs(units_after - section.closing) > _UNIT_TOLERANCE:
            result.warnings.append(f"{scheme.name}: the rows do not add up to the closing units, so some may be missing.")
