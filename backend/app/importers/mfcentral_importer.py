"""MF Central consolidated account statement (PDF): monthly with transactions, half-yearly with holdings only.

It covers the funds of both registrars, CAMS and KFintech, so also those bought through MFU. Rows are read
by the CDSL statement's rules: CAMS wins on dates, and rows already stored from any statement are matched.
"""
from __future__ import annotations

import io
import re
from datetime import date, datetime
from typing import Optional

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from app.engine.mf_scheme_lookup import scheme_name_by_isin
from app.importers.base import ImportResult
from app.importers.cdsl_importer import CDSLImporter, _clean, _number, _Section, _Tables
from app.importers.registry import register_importer

MFC_ID_PREFIX = "mfc_v1_"
_HOLDING = re.compile(r"^(\S+)\s+(IN[A-Z0-9]{10})\s*(.*?)\s*(-?[\d,]+\.\d{3})\s+([\d,]+\.\d{4})\s+([\d,]+\.\d{2})\s+(.*)$")
_ISIN_CELL = re.compile(r"IN[A-Z0-9]{10}")
_HEADING = re.compile(r"^(.*?)\s*ISIN\s*:\s*(IN[A-Z0-9]{10})", re.M)
_ARN = re.compile(r"\s(ARN-\S+|\d+-\d+)(?=\s|$)")
_ACCEPTED = re.compile(r"^(SYS\w*\s+|SYSTEMATIC\s+)?(PURCHASE|INVESTMENT|SIP)\b(?!.*(REVERS|REJECT|SEGREGAT|BONUS))"
                       r"|^(GROSS\s+)?(IDCW|DIVIDEND)\s+REINVEST", re.I)


@register_importer
class MFCentralImporter(CDSLImporter):
    source = "mfcentral"
    asset_type = "MF"
    format = "pdf"
    LABEL = "MF Central statement"
    ID_PREFIX = MFC_ID_PREFIX
    ACCEPTED = _ACCEPTED

    @staticmethod
    def _date(text: str) -> date:
        return datetime.strptime(text, "%d-%b-%Y").date()

    def parse(self, file_bytes: bytes, filename: str = "") -> ImportResult:
        result = ImportResult(source=self.source)
        tables, texts, total = _Tables(), [], None
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                for page in pdf.pages:
                    texts.append(page.extract_text() or "")
                    for table in page.extract_tables():
                        total = self._add(tables, table, total)
        except PdfminerException:
            result.errors.append("This PDF could not be opened. If it needs a password, email it to the statements mailbox, "
                                 "which knows the passwords, or remove the password first.")
            return result

        text = "\n".join(texts)
        period = re.search(r"during the period (\d{2}-[A-Za-z]{3}-\d{4}) to (\d{2}-[A-Za-z]{3}-\d{4})", text)
        if period is None or not (tables.funds or tables.sections):
            result.errors.append("The layout of this MF Central statement was not recognised.")
            return result
        start, end = self._date(period.group(1)), self._date(period.group(2))
        result.statement_start = start
        headings = _HEADING.findall(text)
        if len(headings) != len(tables.sections):
            result.warnings.append("Some funds' transactions could not be told apart, so some may be missing.")
            return result
        for section, (_, isin) in zip(tables.sections, headings):
            section.isin = isin
        pans = sorted(set(re.findall(r"Primary Holder\s+.*?\b([A-Z]{5}\d{4}[A-Z])\b", text)))
        if len(pans) > 1:
            result.warnings.append("The statement covers more than one PAN, so whose funds these are is not certain.")
        tables.fund_total = total
        self._check_totals(tables, result)
        names = {isin: name for name, isin in headings}
        for r in tables.funds:
            r[0] = names.get(r[1]) or scheme_name_by_isin(r[1]) or r[0]
        self._read_funds(tables, end, pans[0] if pans else None, result)
        return result

    @staticmethod
    def _add(tables: _Tables, table: list, total: Optional[float]) -> Optional[float]:
        """Holdings are one cell per fund; transactions a table of six columns, its fund named above it."""
        for r in ([_clean(c) for c in row] for row in table):
            holding = _HOLDING.match(r[0])
            value = re.match(r"Portfolio Value\s+([\d,]+\.\d{2})$", r[0])
            if holding:
                folio, isin, name, units, nav, cost, rest = holding.groups()
                market = next((t for t in rest.split() if re.fullmatch(r"[\d,]+\.\d{2}", t)), "0")
                # The same shape as the CDSL list: name, ISIN, folio, units, NAV, cost, value.
                tables.funds.append([_ARN.sub("", name), isin, folio, units, nav, cost, market])
            elif len(r) >= 7 and _ISIN_CELL.fullmatch(r[1]):           # a column each: folio, ISIN, name, units, NAV, value, cost
                tables.funds.append([r[2], r[1], r[0], r[3], r[4], r[6], r[5]])
            elif value:
                total = (total or 0.0) + _number(value.group(1))
            elif len(r) == 6 and r[1] == "Opening Balance":
                tables.sections.append(_Section(""))
                tables.sections[-1].opening = _number(r[5])
            elif len(r) == 6 and r[1] == "Closing Balance" and tables.sections:
                tables.sections[-1].closing = _number(r[5])
            elif len(r) == 6 and re.fullmatch(r"\d{2}-[A-Za-z]{3}-\d{4}", r[0]) and tables.sections:
                tables.sections[-1].rows.append([*r, "0", "0", "0"])     # no stamp duty, income or capital columns
        return total
