"""Contract notes: what a broker emails for each trading day. One reader per broker, over a shared core."""
from __future__ import annotations

import io
import re
from abc import abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from typing import ClassVar

import pdfplumber

from app.importers.base import BaseImporter, ImportResult, ParsedTransaction
from app.importers.helpers.indian_trades import asset_type_of, trade_ids
from app.importers.registry import register_importer

_VALUE_TOLERANCE = 0.01     # rupees per unit: rates are printed with two decimals, averages with four


@dataclass(frozen=True)
class NoteTrade:
    number: str
    symbol: str
    isin: str               # empty when it is not a share, ETF or bond
    side: str               # BUY or SELL
    units: float
    rate: float             # after brokerage
    brokerage: float
    remarks: str


@dataclass(frozen=True)
class NoteTotal:
    """What the note says was bought or sold of one security, all trades together."""
    isin: str
    side: str
    units: float
    value: float


@dataclass(frozen=True)
class ContractNote:
    day: date
    trades: list[NoteTrade]
    totals: list[NoteTotal]


class ContractNoteImporter(BaseImporter):
    """A broker's class sets `source`, shared with its tradebook so that both give a trade the same ID, and reads the layout."""
    asset_type: ClassVar[str] = "STOCK_IN"
    format: ClassVar[str] = "pdf"

    def __init__(self, **_):
        pass

    @abstractmethod
    def read(self, pdf) -> ContractNote:
        """Everything printed. Raises when the layout is not the one known."""

    def parse(self, file_bytes: bytes) -> ImportResult:
        result = ImportResult(source=self.source)
        try:
            with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
                note = self.read(pdf)
        except Exception:       # damaged, locked, or a value that is not a date or number
            note = None
        if note is None or not note.trades:
            result.errors.append("The layout of this contract note was not recognised.")
            return result
        result.transactions = [self._transaction(note.day, t) for t in note.trades if t.isin]
        result.warnings = _doubts(note)
        return result

    def _transaction(self, day: date, t: NoteTrade) -> ParsedTransaction:
        txn_id, former = trade_ids(self.source, t.number, day, t.side)
        amount = round(t.units * t.rate, 2)
        return ParsedTransaction(
            source=self.source, asset_name=t.symbol, asset_identifier=t.isin, isin=t.isin, asset_type=asset_type_of(t.symbol),
            txn_type=t.side, date=day, units=t.units, price_per_unit=t.rate, amount_inr=-amount if t.side == "BUY" else amount,
            txn_id=txn_id, former_txn_id=former)


def _doubts(note: ContractNote) -> list[str]:
    found = []
    for t in note.trades:
        if not t.isin:
            # TODO: F&O trades. They need holdings with an expiry, and business income in the tax module and the ITR.
            found.append(f"{t.symbol} is not a trade in shares, ETFs or bonds, such as a future or option. It is left out.")
        if t.brokerage:
            found.append(f"{t.symbol}: the note charges brokerage, so the printed rate may differ from the tradebook's price.")
        if t.remarks:
            found.append(f"{t.symbol}: the note has a remark on this trade: {t.remarks[:60]}")

    units, value, names = defaultdict(float), defaultdict(float), {}
    for t in note.trades:
        if t.isin:
            names[t.isin] = t.symbol
            units[t.isin, t.side] += t.units
            value[t.isin, t.side] += t.units * t.rate
    printed = {(p.isin, p.side): p for p in note.totals if p.units}
    for key in sorted(units.keys() | printed.keys()):
        p = printed.get(key)
        if p is None or abs(p.units - units[key]) > 1e-6 or abs(p.value - value[key]) > max(1.0, _VALUE_TOLERANCE * p.units):
            found.append(f"{names.get(key[0], key[0])}: the trades do not add up to the note's own total, so one may be missing.")
    for isin, name in names.items():
        if units[isin, "BUY"] and units[isin, "SELL"]:
            # TODO: intraday trades. The quantity squared off on the day is speculative business income (ITR-3), the rest is
            # delivery. Approving the file today stores all of it as delivery, taxed as capital gains.
            found.append(f"{name} was bought and sold on the same day. Intraday trades are business income, not capital gains.")
    return list(dict.fromkeys(found))


def _number(text: str) -> float:
    text = text.strip().replace(",", "").replace("−", "-")
    if text.startswith("("):
        text = "-" + text.strip("()")
    return float(text or 0)


@register_importer
class ZerodhaContractNoteImporter(ContractNoteImporter):
    source: ClassVar[str] = "zerodha"

    _SECURITY = re.compile(r"(.+)-[A-Z0-9]+/(IN[A-Z0-9]{10})")

    def read(self, pdf) -> ContractNote:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        day = datetime.strptime(re.search(r"Trade Date:\s*(\d\d/\d\d/\d{4})", text)[1], "%d/%m/%Y").date()
        trades, totals, columns = [], [], None
        for page in pdf.pages:
            for table in page.extract_tables():
                rows = [[" ".join((cell or "").split()) for cell in row] for row in table]
                if "Trade No." in rows[0]:
                    columns = rows.pop(0)
                elif len(rows) > 1 and rows[1][0] == "ISIN":
                    totals += [t for row in rows[2:] if re.fullmatch(r"IN[A-Z0-9]{10}", row[0]) for t in self._totals(row)]
                    continue
                elif columns is None or len(rows[0]) != len(columns):       # the list may go on over the page without a heading
                    continue
                trades += [self._trade(dict(zip(columns, row))) for row in rows if any(row)]
        return ContractNote(day, trades, totals)

    @staticmethod
    def _totals(row: list[str]) -> list[NoteTotal]:
        return [NoteTotal(row[0], "BUY", _number(row[2]), _number(row[6])), NoteTotal(row[0], "SELL", _number(row[7]), _number(row[11]))]

    def _trade(self, row: dict[str, str]) -> NoteTrade:
        def cell(name: str) -> str:
            return next(value for column, value in row.items() if column.startswith(name))

        described = cell("Security / Contract").replace(" ", "")
        security = self._SECURITY.fullmatch(described)
        if not re.fullmatch(r"\d+", cell("Trade No.")):
            raise ValueError("a row without a trade number")
        return NoteTrade(
            number=cell("Trade No."), symbol=security[1] if security else described, isin=security[2] if security else "",
            side={"B": "BUY", "S": "SELL"}[cell("Buy(B)")], units=_number(cell("Quantity")), rate=_number(cell("Net Rate")),
            brokerage=_number(cell("Brokerage")), remarks=cell("Remarks"))
