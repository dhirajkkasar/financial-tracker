"""Read the tax already paid from a Form 26AS or an income-tax challan receipt.

Both are text PDFs from government portals. Error messages never quote the file:
it holds the taxpayer's PAN and address.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import datetime

_PAN = r"[A-Z]{5}\d{4}[A-Z]"
_AMOUNT = r"\(?-?[\d,]+\.\d{2}\)?"
_DATE = r"\d{2}-[A-Z][a-z]{2}-\d{4}"
_PARTY = re.compile(rf"^\d+ (.+) ([A-Z]{{4}}\d{{5}}[A-Z]) ({_AMOUNT}) ({_AMOUNT}) ({_AMOUNT})$")
# The status column is absent from Part II (Form 15G/15H), where no tax is deducted.
_ENTRY = re.compile(
    rf"^\d+ (\S+) {_DATE} (?:([A-Z]) )?(?:{_DATE}|-) (?:\S+ )?({_AMOUNT}) ({_AMOUNT}) ({_AMOUNT})$"
)
_FINAL = {None, "F", "P"}      # booked against the PAN: Final, or Provisional (government)


@dataclass
class TaxCredit:
    """One party's payments under one section."""

    name: str
    tan: str
    section: str
    gross: float = 0.0
    tax: float = 0.0            # booked, so claimable
    unconfirmed: float = 0.0    # deducted, but not booked against the PAN yet


@dataclass
class Form26AS:
    pan: str
    fy_label: str
    tds: list[TaxCredit]
    tcs: list[TaxCredit]
    warnings: list[str] = field(default_factory=list)


@dataclass
class ChallanReceipt:
    pan: str
    fy_label: str
    bsr_code: str
    date: str
    serial: str
    amount: float


def pdf_text(data: bytes) -> str:
    import pdfplumber

    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n".join(page.extract_text() or "" for page in pdf.pages)
    except Exception as exc:  # pdfplumber raises a variety of parse errors
        raise ValueError(
            "Could not open this PDF. If it asks for a password, open it and save a copy without one"
        ) from exc


def parse_tax_statement(data: bytes) -> Form26AS | ChallanReceipt:
    text = pdf_text(data)
    if re.search(r"Annual Tax Statement", text):
        return _parse_26as(text)
    if re.search(r"Challan Receipt", text, re.IGNORECASE):
        return _parse_challan(text)
    raise ValueError("This is neither a Form 26AS nor an income tax challan receipt")


# ── Form 26AS ─────────────────────────────────────────────────────────────────

def _money(text: str) -> float:
    """``(285.00)`` and ``-285.00`` both mean a reversal."""
    value = float(re.sub(r"[(),-]", "", text))
    return -value if "(" in text or "-" in text else value


def _parts(text: str) -> dict[str, str]:
    """``{"I": body, "II": body, ...}``"""
    pieces = re.split(r"^PART[ -]([IVX]+)\b", text, flags=re.MULTILINE)
    out: dict[str, str] = {}
    for name, body in zip(pieces[1::2], pieces[2::2]):
        out.setdefault(name, body)
    return out


def _credits(body: str, warnings: list[str]) -> list[TaxCredit]:
    found: dict[tuple[str, str], TaxCredit] = {}
    party: tuple[str, str] | None = None
    stated = seen = 0.0
    naming = False              # a long name continues on the lines below its figures

    def close() -> None:
        if party and abs(stated - seen) > 1:
            warnings.append(f"{party[0]}: the entries read from Form 26AS do not add up to its total; check them")

    for line in body.splitlines():
        line = line.strip()
        if m := _PARTY.match(line):
            close()
            party, stated, seen, naming = (m[1], m[2]), _money(m[3]), 0.0, True
        elif line.startswith(("Sr. No.", "Assessee PAN")):
            naming = False
        elif party and (m := _ENTRY.match(line)):
            naming = False
            row = found.setdefault((party[1], m[1]), TaxCredit(party[0], party[1], m[1]))
            gross, deducted, deposited = (_money(m[i]) for i in (3, 4, 5))
            seen += gross
            row.gross += gross
            booked = deposited if m[2] in _FINAL else 0.0
            row.tax += booked
            row.unconfirmed += deducted - booked
        elif naming and party and line:
            party = (f"{party[0]} {line}", party[1])
    close()
    return list(found.values())


def _parse_26as(text: str) -> Form26AS:
    pan = re.search(rf"\(PAN\)\s*({_PAN})", text)
    year = re.search(r"Financial Year\s*(\d{4}-\d{2})", text)
    parts = _parts(text)
    if not (pan and year and "I" in parts):
        raise ValueError("Could not read this Form 26AS")
    warnings: list[str] = []
    tds = _credits(parts["I"], warnings) + _credits(parts.get("II", ""), warnings)
    tcs = _credits(parts.get("VI", ""), warnings)
    for name, what in (
        ("III", "winnings or benefits (Part III)"),
        ("IV", "property, rent or crypto tax (Part IV)"),
        ("V", "crypto sales (Part V)"),
    ):
        if name in parts and "No Transactions Present" not in parts[name]:
            warnings.append(f"Form 26AS also lists {what}, which this app cannot read; add it by hand")
    return Form26AS(pan[1], year[1], tds, tcs, warnings)


# ── Challan receipt ───────────────────────────────────────────────────────────

def _parse_challan(text: str) -> ChallanReceipt:
    def value(label: str, pattern: str) -> str:
        m = re.search(rf"^{label}\s*:\s*{pattern}", text, re.MULTILINE | re.IGNORECASE)
        if not m:
            raise ValueError("Could not read this challan receipt")
        return m[1]

    if value("Major Head", r".*\((\d{4})\)") != "0021" or value("Minor Head", r".*\((\d{3})\)") not in {"100", "300"}:
        raise ValueError("This challan is not advance or self-assessment income tax")
    return ChallanReceipt(
        pan=value("PAN", rf"({_PAN})"),
        fy_label=value("Financial Year", r"(\d{4}-\d{2})"),
        bsr_code=value("BSR code", r"(\w{7})"),
        date=datetime.strptime(value("Date of Deposit", rf"({_DATE})"), "%d-%b-%Y").date().isoformat(),
        serial=value("Challan No", r"(\d{1,5})\b"),
        amount=float(value(r"Amount \(in Rs\.\)", r"\D*([\d,]+(?:\.\d+)?)").replace(",", "")),
    )
