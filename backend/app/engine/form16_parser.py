"""Deterministic Form 16 parser.

Three layers, each testable on its own:

    parse_form16_text(text) -> Form16SummaryIn     # pure, label/regex driven
    parse_form16_pdf(bytes) -> Form16SummaryIn     # pdfplumber -> text -> above

The parser never guesses. Any label it cannot resolve is recorded in
``Form16SummaryIn.warnings`` and the value keeps its zero default, so the caller
can ask the user to correct it rather than silently filing a wrong number.
"""
from __future__ import annotations

import io
import re
from datetime import datetime
from typing import Optional

from app.schemas.itr_models import Form16SummaryIn

_PAN = r"[A-Z]{5}[0-9]{4}[A-Z]"
_TAN = r"[A-Z]{4}[0-9]{5}[A-Z]"

_EMPLOYER_NAME_LABELS = [
    "Name and address of the Employer",
    "Name of the Employer",
    "Employer Name",
]
_EMPLOYER_TAN_LABELS = [
    "TAN of the Deductor",
    "TAN of the Employer",
    "TAN of Employer",
    "TAN",
]
_EMPLOYER_PAN_LABELS = ["PAN of the Deductor", "PAN of the Employer"]
_EMPLOYEE_NAME_LABELS = [
    "Name and address of the Employee",
    "Name of the Employee",
    "Employee Name",
]
_EMPLOYEE_PAN_LABELS = ["PAN of the Employee", "PAN of Employee", "Employee PAN"]

# Money fields: label alternatives -> Form16SummaryIn attribute.
_MONEY_FIELDS: list[tuple[str, list[str]]] = [
    ("gross_salary", ["Gross Salary"]),
    ("exemptions_10", ["Exemptions under section 10", "Exemptions u/s 10"]),
    ("perquisites", ["Perquisites"]),
    (
        "standard_deduction",
        ["Standard deduction under section 16(ia)", "Standard deduction"],
    ),
    ("professional_tax", ["Professional tax under section 16(iii)", "Professional tax"]),
    ("total_taxable_income", ["Total Taxable Income", "Taxable Income"]),
    ("tds", ["Total amount of tax deducted", "Total Tax Deducted", "Total TDS"]),
]

# Fields we insist on: if unresolved the summary is flagged, not silently zeroed.
_REQUIRED = [
    ("employer_tan", _EMPLOYER_TAN_LABELS),
    ("employee_pan", _EMPLOYEE_PAN_LABELS),
    ("gross_salary", ["Gross Salary"]),
    ("standard_deduction", ["Standard deduction under section 16(ia)", "Standard deduction"]),
    ("tds", ["Total amount of tax deducted", "Total Tax Deducted", "Total TDS"]),
]

_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")


def _to_float(raw: str) -> Optional[float]:
    cleaned = raw.replace(",", "").replace("₹", "").strip()
    return float(cleaned) if cleaned else None


def _find_code(text: str, labels: list[str], pattern: str) -> Optional[str]:
    """The first ``pattern`` appearing on (or just after) a label line."""
    for label in labels:
        m = re.search(
            re.escape(label) + r"[^\n]*?(" + pattern + r")",
            text,
            re.IGNORECASE,
        )
        if m:
            return m.group(1).upper()
    return None


def _find_line(text: str, labels: list[str]) -> Optional[str]:
    """The remainder of the first label line (used for names/addresses)."""
    for label in labels:
        m = re.search(re.escape(label) + r"[ \t]*[:\-]?[ \t]*(.*)", text, re.IGNORECASE)
        if m and m.group(1).strip():
            return m.group(1).strip()
    return None


def _find_amount(text: str, labels: list[str]) -> Optional[float]:
    """The last number on the first label line that carries one.

    Taking the *last* number skips embedded digits inside a label such as
    "Standard deduction under section 16(ia)     75000.00".
    """
    for label in labels:
        for m in re.finditer(re.escape(label), text, re.IGNORECASE):
            tail = text[m.end():]
            lines = tail.split("\n")
            for line in lines[:2]:  # allow the value to spill to the next line
                numbers = _NUMBER.findall(line)
                if numbers:
                    amount = _to_float(numbers[-1])
                    if amount is not None:
                        return amount
    return None


def _find_period(text: str) -> tuple[Optional[str], Optional[str]]:
    m = re.search(
        r"Period[^\n]*?(\d{4}-\d{2}-\d{2})\s*(?:to|To|-)\s*(\d{4}-\d{2}-\d{2})",
        text,
    )
    if m:
        return m.group(1), m.group(2)
    m = re.search(r"(\d{2}-[A-Z][a-z]{2}-\d{4})\s+(\d{2}-[A-Z][a-z]{2}-\d{4})", text)
    if m:
        return tuple(  # type: ignore[return-value]
            datetime.strptime(d, "%d-%b-%Y").date().isoformat() for d in m.groups()
        )
    dates = re.findall(r"\d{4}-\d{2}-\d{2}", text)
    if len(dates) >= 2:
        return dates[0], dates[1]
    return None, None


# ── Government (TRACES) layout ────────────────────────────────────────────────
# Labels wrap around their own value ("Value of perquisites under section 17(2)
# (as per Form No. 12BA,\n(b) 480000.00\nwherever applicable)"), so an amount is a
# number with paise, read from the stretch between one label and the next.

_PAISE = re.compile(r"(?<![\d.])\d[\d,]*\.\d{2}(?!\d)")
_TRACES_MARK = re.compile(r"provisions contained in section 17\(1\)", re.IGNORECASE)

_VIA_SECTIONS: list[tuple[str, str]] = [   # first match wins: specific before general
    (r"80CCD\s*\(1B\)", "Section80CCD1B"),
    (r"80CCD\s*\(2\)", "Section80CCDEmployer"),
    (r"80CCD\s*\(1\)", "Section80CCDEmployeeOrSE"),
    (r"80CCH", "AnyOthSec80CCH"),
    (r"80CCC", "Section80CCC"),
    (r"80C\b", "Section80C"),
    (r"80D\b", "Section80D"),
    (r"80E\b", "Section80E"),
    (r"80G\b", "Section80G"),
    (r"80TTA", "Section80TTA"),
]


def _between(text: str, start: str, stop: str) -> Optional[list[float]]:
    """Amounts between two label patterns; ``None`` when there are none."""
    m = re.search(start + r"(.*?)" + stop, text, re.IGNORECASE | re.DOTALL)
    found = [float(n.replace(",", "")) for n in _PAISE.findall(m.group(1))] if m else []
    return found or None


def _traces_chapter_via(text: str, warnings: list[str]) -> dict[str, float]:
    m = re.search(
        r"10\.\s*Deductions under Chapter VI-A(.*?)Aggregate of deductible amount(.*?)"
        r"12\.\s*Total taxable income",
        text, re.IGNORECASE | re.DOTALL,
    )
    if not m:
        warnings.append("Could not parse 'Deductions under Chapter VI-A' from Form 16")
        return {}
    claims: dict[str, float] = {}
    rows = re.split(r"\n(?=(?:\(\w\) )?(?:Total )?(?:Deductions? |Amount Deductible|of amount))", m.group(1))
    for row in rows:
        amounts = _PAISE.findall(row)
        if not amounts or re.search(r"Total deduction under section 80C", row, re.IGNORECASE):
            continue
        amount = float(amounts[-1].replace(",", ""))   # the deductible column is last
        key = next((k for p, k in _VIA_SECTIONS if re.search(p, row)), None)
        if amount and key:
            claims[key] = claims.get(key, 0.0) + amount
    stated = _PAISE.findall(m.group(2))
    if not stated or abs(float(stated[0].replace(",", "")) - sum(claims.values())) > 1:
        warnings.append(
            "The Chapter VI-A deductions read from Form 16 do not add up to its total — check them"
        )
    return claims


def _parse_traces(text: str, warnings: list[str]) -> dict[str, object]:
    def amount(label: str, start: str, stop: str, *, required: bool = True) -> float:
        found = _between(text, start, stop)
        if found is None:
            if required:
                warnings.append(f"Could not parse '{label}' from Form 16")
            return 0.0
        return found[0]

    salary = amount("Salary under section 17(1)", r"contained in section 17\(1\)", r"Value of perquisites")
    perquisites = amount("Perquisites under section 17(2)", r"perquisites under section 17\(2\)", r"Profits in lieu")
    profits = amount("Profits in lieu under section 17(3)", r"in lieu of salary under section 17\(3\)", r"\(d\) Total")
    gross = amount("Gross Salary", r"\(d\) Total", r"\(e\) Reported")
    others = amount("Salary from other employers", r"from other employer\(s\)", r"2\. Less", required=False)
    exempt = amount("Exemptions under section 10", r"Total amount of exemption claimed under section 10", r"Total amount of salary received")
    standard = amount("Standard deduction under section 16(ia)", r"section 16\(ia\)", r"\n")
    entertainment = amount("Entertainment allowance", r"section 16\(ii\)", r"\n", required=False)
    professional = amount("Tax on employment under section 16(iii)", r"section 16\(iii\)", r"\n")
    head = amount("Income chargeable under the head Salaries", r"chargeable under the head .Salaries.", r"7\. Add")
    house = amount("House property", r"from house property reported by", r"\(b\) Income under", required=False)
    other = amount("Other sources", r"Other Sources offered for TDS", r"\n", required=False)
    taxable = amount("Total taxable income", r"12\. Total taxable income", r"\n")

    # The form states its own arithmetic: a misread figure breaks it.
    if abs(salary + perquisites + profits - gross) > 1:
        warnings.append("Form 16 salary parts 17(1) + 17(2) + 17(3) do not add up to Gross Salary — check them")
    if abs(gross - exempt - standard - entertainment - professional + others - head) > 1:
        warnings.append("Form 16 figures do not add up to 'Income chargeable under Salaries' — check them")
    if others:
        warnings.append(f"Form 16 includes Rs {others:,.0f} from other employer(s) — attach their Form 16 too")
    if entertainment:
        warnings.append("Form 16 has an entertainment allowance deduction, which is not supported — add it by hand")
    if house or other:
        warnings.append("Form 16 includes other income you reported to the employer — enter it under other income")

    # Part A total: paid, deducted, deposited.
    m = re.search(r"Total \(Rs\.\)\s+([\d,.]+)\s+([\d,.]+)\s+([\d,.]+)", text)
    tds = float(m.group(2).replace(",", "")) if m else 0.0
    if not m:
        warnings.append("Could not parse 'Total amount of tax deducted' from Form 16")
    elif m.group(2) != m.group(3):
        warnings.append("Form 16 shows less tax deposited than deducted — check Form 26AS before claiming it")

    name = re.search(r"Name and address of the Employer/[^\n]*\n([^\n]+)", text)
    opted = re.search(r"opting out of taxation u/s 115BAC\(1A\)\?\s*(Yes|No)", text, re.IGNORECASE)
    return {
        "employer_name": name.group(1).strip() if name else "",
        "employer_address": "",
        "employee_name": "",        # both names share one line here, so they cannot be told apart
        "gross_salary": gross,
        "perquisites": perquisites,
        "profits_in_lieu": profits,
        "basic_salary": basic_pay(text, salary),
        "exemptions_10": exempt,
        "standard_deduction": standard,
        "professional_tax": professional,
        "total_taxable_income": taxable,
        "tds": tds,
        "chapter_via": _traces_chapter_via(text, warnings),
        "opted_out_115bac": bool(opted and opted.group(1).lower() == "yes"),
    }


# Some employers add an annexure that lists the parts of the salary under 17(1).
_BASIC_WORDS = {"ann", "annual", "basic", "pay", "salary", "da", "dearness", "allowance", "arrear", "arrears", "of", "and"}


def basic_pay(text: str, salary_17_1: float) -> Optional[float]:
    """Basic pay with dearness allowance, from the annexure. ``None`` unless its parts reach the salary on the form."""
    m = re.search(r"Annexure to Form No\.? ?16\b.*?Sec(?:tion)? ?17\(1\)[^\n]*\n(.*?)^Total\s+([\d,]+\.\d{2})",
                  text, re.IGNORECASE | re.DOTALL | re.MULTILINE)
    if not m:
        return None
    rows = [(name, float(value.replace(",", ""))) for name, value
            in re.findall(r"^(.+?)\s+([\d,]+\.\d{2})\s*$", m.group(1), re.MULTILINE)]
    total = float(m.group(2).replace(",", ""))
    if abs(total - salary_17_1) > 1 or abs(sum(v for _, v in rows) - total) > 1:
        return None
    basic, found = 0.0, False
    for name, value in rows:
        words = set(re.findall(r"[a-z]+", name.lower()))
        if words <= _BASIC_WORDS and words & {"basic", "da", "dearness"}:
            basic += value
            found = found or "basic" in words
    return basic if found else None


def _split_name_address(blob: Optional[str]) -> tuple[str, str]:
    if not blob:
        return "", ""
    parts = [p.strip() for p in blob.split(",", 1)]
    name = parts[0]
    address = parts[1] if len(parts) > 1 else ""
    return name, address


def parse_form16_text(text: str) -> Form16SummaryIn:
    warnings: list[str] = []

    employer_blob = _find_line(text, _EMPLOYER_NAME_LABELS)
    employee_blob = _find_line(text, _EMPLOYEE_NAME_LABELS)
    employer_name, employer_address = _split_name_address(employer_blob)
    employee_name, _ = _split_name_address(employee_blob)

    employer_tan = _find_code(text, _EMPLOYER_TAN_LABELS, _TAN)
    employee_pan = _find_code(text, _EMPLOYEE_PAN_LABELS, _PAN)
    period_from, period_to = _find_period(text)

    values: dict[str, object] = {
        "employer_name": employer_name,
        "employer_address": employer_address,
        "employer_tan": employer_tan or "",
        "employee_pan": employee_pan or "",
        "employee_name": employee_name,
        "period_from": period_from,
        "period_to": period_to,
    }

    if _TRACES_MARK.search(text):
        for value, label in ((employer_tan, "TAN of the Deductor"), (employee_pan, "PAN of the Employee")):
            if not value:
                warnings.append(f"Could not parse '{label}' from Form 16")
        values.update(_parse_traces(text, warnings))
        values["warnings"] = warnings
        return Form16SummaryIn(**values)  # type: ignore[arg-type]

    for attr, labels in _MONEY_FIELDS:
        amount = _find_amount(text, labels)
        values[attr] = amount if amount is not None else 0.0

    resolved = {
        "employer_tan": employer_tan,
        "employee_pan": employee_pan,
        **{attr: _find_amount(text, labels) for attr, labels in _MONEY_FIELDS},
    }
    for attr, labels in _REQUIRED:
        if not resolved.get(attr):
            warnings.append(f"Could not parse '{labels[0]}' from Form 16")

    values["warnings"] = warnings
    return Form16SummaryIn(**values)  # type: ignore[arg-type]


def parse_form16_pdf(file_bytes: bytes) -> Form16SummaryIn:
    """Extract text from a Form 16 PDF and parse it."""
    import pdfplumber  # imported lazily: the text layer stays dependency-free

    pages: list[str] = []
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            pages.append(page.extract_text() or "")
    return parse_form16_text("\n".join(pages))
