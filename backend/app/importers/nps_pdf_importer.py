"""NPS transaction statement as PDF, both tiers in one file.

Until August 2026 the schemes were side by side in one table; since then each has its own.
Either is turned into the rows of the CSV statement, which NPSImporter reads.
"""
from __future__ import annotations

import io
import re
from typing import Optional

import pdfplumber
from pdfplumber.utils.exceptions import PdfminerException

from app.importers.base import ImportResult
from app.importers.nps_csv_importer import NPSImporter
from app.importers.registry import register_importer

_SCHEME = re.compile(r"\bSCHEME\b.*\bTIER\b", re.I)
_DATE = re.compile(r"\d{2}-[A-Za-z]{3}-\d{2,4}")
_UNIT_TOLERANCE = 0.001


def _clean(cell: Optional[str]) -> str:
    return " ".join((cell or "").split())


def _words(description: str) -> str:
    """The CSV has no comma in "March,2025" and "Q4, 2024-2025"."""
    return re.sub(r"\b(Q\d), ", r"\1 ", re.sub(r"([A-Za-z]),(\d{4})\b", r"\1\2", description))


class _Statement:
    def __init__(self):
        self.blocks: dict[str, list[dict]] = {}     # scheme -> rows as in the CSV
        self.held: dict[str, str] = {}              # scheme -> units in the summary
        self._columns: list[tuple[str, int]] = []   # side by side: (scheme, its first column)
        self._scheme: Optional[str] = None          # one by one: the scheme being read
        self._width = 0

    def add(self, table: list[list[Optional[str]]]) -> None:
        rows = [[_clean(c) for c in r] for r in table]
        first = rows[0]
        if first[0] == "Particulars":
            self._summary(rows)
        elif first[:2] == ["Date", "Particulars"] and any(_SCHEME.search(c) for c in first):
            self._scheme = None
            self._columns = [(c, i) for i, c in enumerate(first) if _SCHEME.search(c)]
            self._width = len(first)
            self._side_by_side(rows[1:])
        elif _SCHEME.search(first[0]) and len(rows) > 1 and rows[1][:2] == ["Date", "Description"]:
            self._columns, self._scheme, self._width = [], first[0], len(first)
            self._one_by_one(rows[2:])
        elif len(first) == self._width and (_DATE.fullmatch(first[0]) or first[0] == ""):
            # The rest of a table from the page before, which has no heading of its own.
            self._one_by_one(rows) if self._scheme else self._side_by_side(rows)
        else:
            self._columns, self._scheme, self._width = [], None, 0

    def _summary(self, rows: list[list[str]]) -> None:
        head = rows[0]
        for r in rows[1:]:
            if r[0] == "Total Units":
                self.held.update({head[i]: r[i] for i in range(len(head)) if _SCHEME.search(head[i])})
            elif _SCHEME.search(r[0]) and len(r) > 2:
                self.held[r[0]] = r[2]

    def _one_by_one(self, rows: list[list[str]]) -> None:
        for day, words, amount, nav, units in rows:
            if _DATE.fullmatch(day):
                self._add_row(self._scheme, day, words, amount, units, nav)

    def _side_by_side(self, rows: list[list[str]]) -> None:
        for r in rows:
            for scheme, i in self._columns:
                if _DATE.fullmatch(r[0]):
                    self._add_row(scheme, r[0], r[1], r[i], r[i + 1])
                elif r[0] == "" and self.blocks.get(scheme) and re.fullmatch(r"[\d,.]+", r[i]):
                    self.blocks[scheme][-1]["nav"] = r[i]       # printed below the amount

    def _add_row(self, scheme, day, words, amount, units, nav="") -> None:
        self.blocks.setdefault(scheme, []).append(
            {"date": day, "description": _words(words), "amount": amount, "nav": nav, "units": units})


@register_importer
class NPSPDFImporter(NPSImporter):
    format = "pdf"

    def parse(self, file_bytes: bytes, filename: str = "") -> ImportResult:
        result = ImportResult(source="nps")
        statement = _Statement()
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                for page in pdf.pages:
                    for table in page.extract_tables():
                        statement.add(table)
        except PdfminerException:
            result.errors.append("This PDF could not be opened. If it needs a password, email it to the statements mailbox, "
                                 "which knows the passwords, or remove the password first.")
            return result
        if not statement.blocks:
            result.errors.append("The layout of this NPS statement was not recognised.")
            return result

        for scheme, rows in statement.blocks.items():
            self._read_scheme(scheme, rows, "II" if re.search(r"TIER\s*-?\s*II\b", scheme, re.I) else "I", result)
        closing = {c.name: c.units for c in result.closing_units}
        for scheme, units in statement.held.items():
            if abs((self._parse_amount(units) or 0.0) - closing.get(scheme, 0.0)) > _UNIT_TOLERANCE:
                result.warnings.append(f"{scheme}: the summary shows {units} units, but its transactions do not end there.")
        return result
