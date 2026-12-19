"""Tax already paid: TDS, TCS and challans, in each form's own shape.

ITR-1 and ITR-2 hold the same facts under different names. Totals are summed from
the rounded rows, so the schedules always tie to Part B's "taxes paid".
"""
from __future__ import annotations

import re
from datetime import date

from app.engine.itr.rounding import rupees
from app.engine.tax_statement_parser import AnnualInformation, ChallanReceipt, Form26AS
from app.schemas.itr_models import AisIncomeIn, ChallanIn, ReturnInput, TcsCreditIn, TdsCreditIn

# Section as printed in Form 26AS -> the schema's code, and the head it belongs to.
TDS_SECTIONS: dict[str, tuple[str, str]] = {
    "192A": ("192A", "OS"),   # PF withdrawal
    "193": ("193", "OS"),     # interest on securities
    "194": ("194", "OS"),     # dividends
    "194A": ("94A", "OS"),    # bank / deposit interest
    "194DA": ("4DA", "OS"),   # life insurance
    "194K": ("94K", "OS"),    # mutual fund income
}
_INTEREST = {"193", "194A"}
_DIVIDEND = {"194", "194K"}
_TAN = re.compile(r"[A-Z]{4}\d{5}[A-Z]")
_BSR = re.compile(r"\d{3}[0-9A-Z]{4}")


def _section(value: str) -> str:
    return value.strip().upper().replace(" ", "")


def _fy_start(inp: ReturnInput) -> int:
    return int(inp.fy_label[:4])


def _paid_on(value: str) -> date | None:
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


# ── checks ────────────────────────────────────────────────────────────────────

def problems(inp: ReturnInput) -> list[str]:
    """Rows that cannot be filed as they stand."""
    out: list[str] = []
    for f in inp.salary:
        if f.tds and not _TAN.fullmatch(f.employer_tan):
            out.append(f"Form 16 of {f.employer_name or 'an employer'}: its TDS needs the employer's TAN")
    for i, t in enumerate(inp.tds_credits, 1):
        who = f"TDS row {i} ({t.deductor_name})" if t.deductor_name else f"TDS row {i}"
        if not t.deductor_name.strip():
            out.append(f"{who}: enter the deductor's name")
        if not _TAN.fullmatch(t.tan.strip().upper()):
            out.append(f"{who}: the deductor's TAN is missing or malformed")
        if _section(t.section) not in TDS_SECTIONS:
            out.append(f"{who}: section {t.section or '(blank)'} is not supported; "
                       f"use one of {', '.join(TDS_SECTIONS)}")
        if t.tds > t.gross_amount:
            out.append(f"{who}: the tax deducted is more than the amount paid")
    for i, t in enumerate(inp.tcs_credits, 1):
        if not t.collector_name.strip() or not _TAN.fullmatch(t.tan.strip().upper()):
            out.append(f"TCS row {i}: enter the collector's name and TAN")
    for i, c in enumerate(inp.challans, 1):
        paid = _paid_on(c.date)
        if not _BSR.fullmatch(c.bsr_code.strip().upper()):
            out.append(f"Challan {i}: the BSR code must be 7 characters")
        if not re.fullmatch(r"\d{1,5}", c.serial.strip()):
            out.append(f"Challan {i}: the challan number must be up to 5 digits")
        if paid is None or paid < date(_fy_start(inp), 4, 1):
            out.append(f"Challan {i}: the date must be on or after 1 April {_fy_start(inp)}")
    return out


def undeclared_income(inp: ReturnInput, interest: float, dividends: float) -> list[str]:
    """Income reported by others that the return does not declare in full."""
    if inp.ais:
        ais = inp.ais
        reported_interest = ais.savings_interest + ais.deposit_interest + ais.other_interest + ais.refund_interest
        return [
            f"The AIS reports Rs {reported:,.0f} of {label} but the return declares "
            f"Rs {declared:,.0f}, Rs {reported - declared:,.0f} less. Declare it, or if the AIS is wrong "
            "send feedback on it from the tax portal"
            for label, reported, declared in (
                ("interest", reported_interest, interest), ("dividends", ais.dividends, dividends)
            )
            if reported - declared > 1
        ]
    out = []
    for label, sections, declared in (
        ("interest", _INTEREST, interest), ("dividends", _DIVIDEND, dividends)
    ):
        reported = sum(t.gross_amount for t in inp.tds_credits if _section(t.section) in sections)
        if reported - declared > 1:
            out.append(
                f"Your deductors reported Rs {reported:,.0f} of {label} but the return declares "
                f"Rs {declared:,.0f}: Rs {reported - declared:,.0f} is missing"
            )
    return out


# ── filling them in from the official documents ────────────────────────────────

def merge_26as(inp: ReturnInput, statement: Form26AS) -> list[str]:
    """Put a Form 26AS's credits on the return; returns what needs attention.

    Rows from an earlier upload, and typed rows for the same TAN and section, are
    replaced. Other typed rows stay.
    """
    notes = list(statement.warnings)
    tds: list[TdsCreditIn] = []
    for c in statement.tds:
        if c.unconfirmed > 1:
            notes.append(
                f"{c.name}: Rs {c.unconfirmed:,.0f} of tax is not confirmed in Form 26AS yet, so it is not "
                "claimed. Ask them to correct their statement, then upload again"
            )
        if c.section == "192":
            notes.extend(_salary_notes(inp, c))
        elif c.section in TDS_SECTIONS or c.tax:
            tds.append(TdsCreditIn(
                deductor_name=c.name, tan=c.tan, section=c.section,
                gross_amount=max(0.0, c.gross), tds=max(0.0, c.tax), source="26AS",
            ))
        elif c.gross:
            notes.append(f"{c.name}: Rs {c.gross:,.0f} under section {c.section} is not supported; add it by hand")
        if c.section == "192A" and c.gross:
            notes.append(f"{c.name}: you withdrew Rs {c.gross:,.0f} of PF. If it is taxable, add it to the income")
    found = {(t.tan, _section(t.section)) for t in tds}
    inp.tds_credits = [
        t for t in inp.tds_credits
        if t.source != "26AS" and (t.tan.strip().upper(), _section(t.section)) not in found
    ] + tds

    tcs_by_tan: dict[str, TcsCreditIn] = {}
    for c in statement.tcs:
        row = tcs_by_tan.setdefault(c.tan, TcsCreditIn(collector_name=c.name, tan=c.tan, source="26AS"))
        row.amount += max(0.0, c.tax)
    inp.tcs_credits = [
        t for t in inp.tcs_credits if t.source != "26AS" and t.tan.strip().upper() not in tcs_by_tan
    ] + [t for t in tcs_by_tan.values() if t.amount]

    dividends = sum(t.gross_amount for t in tds if _section(t.section) in _DIVIDEND)
    if dividends and not inp.other_income.dividends:
        inp.other_income.dividends = dividends
        notes.append(
            f"Filled in Rs {dividends:,.0f} of dividends. Form 26AS may not list every company; check the AIS"
        )
    return notes


_AIS_FIELDS = {     # AIS total -> the cell it fills
    "savings_interest": "savings_interest",
    "deposit_interest": "term_deposit_interest_override",
    "other_interest": "other_interest",
    "refund_interest": "interest_on_it_refund",
    "dividends": "dividends",
}


def merge_ais(inp: ReturnInput, statement: AnnualInformation) -> list[str]:
    """Fill interest and dividends from the AIS; amounts the taxpayer typed stay."""
    oi, earlier = inp.other_income, inp.ais or AisIncomeIn()
    from_26as = sum(
        t.gross_amount for t in inp.tds_credits if t.source == "26AS" and _section(t.section) in _DIVIDEND
    )
    notes = [
        "The AIS can repeat, misstate or miss income. Check these figures against bank interest certificates "
        "and your own dividend records"
    ] if statement.payers else []
    for name, payers in statement.payers.items():
        notes.append(f"{name.replace('_', ' ').capitalize()}: " + ", ".join(f"{p} Rs {v:,.0f}" for p, v in payers.items()))
    notes += statement.warnings
    inp.ais = AisIncomeIn(**{name: getattr(statement, name) for name in _AIS_FIELDS})
    for name, cell in _AIS_FIELDS.items():
        current, reported, before = getattr(oi, cell), getattr(statement, name), getattr(earlier, name)
        ours = not current or current == before or (name == "dividends" and current == from_26as)
        if ours and (reported or before):
            setattr(oi, cell, reported)
        elif reported and abs(current - reported) > 1:
            notes.append(
                f"Kept the Rs {current:,.0f} you entered for {name.replace('_', ' ')}; the AIS reports Rs {reported:,.0f}"
            )
    return notes


def _salary_notes(inp: ReturnInput, credit) -> list[str]:
    forms = [f for f in inp.salary if f.employer_tan == credit.tan]
    if not forms:
        return [f"{credit.name} paid you a salary: attach its Form 16"]
    claimed = sum(f.tds for f in forms)
    if abs(claimed - credit.tax) > 1:
        return [f"{credit.name}: the Form 16 shows Rs {claimed:,.0f} of tax but Form 26AS shows Rs {credit.tax:,.0f}"]
    return []


def merge_challan(inp: ReturnInput, receipt: ChallanReceipt) -> None:
    row = ChallanIn(bsr_code=receipt.bsr_code, date=receipt.date, serial=receipt.serial, amount=receipt.amount)

    def key(c: ChallanIn) -> tuple[str, str, int]:
        return c.bsr_code.strip(), c.date, int(c.serial) if c.serial.strip().isdigit() else -1

    inp.challans = [c for c in inp.challans if key(c) != key(row)] + [row]


# ── rows ──────────────────────────────────────────────────────────────────────

def _party(tan: str, name: str) -> dict:
    return {"TAN": tan.strip().upper(), "EmployerOrDeductorOrCollecterName": name.strip() or "NA"}


def _salary_rows(inp: ReturnInput) -> list[dict]:
    return [
        {
            "EmployerOrDeductorOrCollectDetl": _party(f.employer_tan, f.employer_name),
            "IncChrgSal": max(0, rupees(
                f.gross_salary - f.exemptions_10 - f.standard_deduction - f.professional_tax
                if f.gross_salary else f.total_taxable_income
            )),
            "TotalTDSSal": rupees(f.tds),
        }
        for f in inp.salary if f.tds
    ]


def _challan_rows(inp: ReturnInput) -> list[dict]:
    return [
        {"BSRCode": c.bsr_code.strip().upper(), "DateDep": c.date,
         "SrlNoOfChaln": int(c.serial), "Amt": rupees(c.amount)}
        for c in inp.challans if c.amount
    ]


def _block(rows: list[dict], rows_key: str, total_key: str, total: int) -> dict | None:
    return {rows_key: rows, total_key: total} if rows else None


def build(inp: ReturnInput, form: str) -> tuple[dict[str, dict], dict[str, int]]:
    """``(schedules to add to the form body, the TaxesPaid cells)``."""
    salary, challans = _salary_rows(inp), _challan_rows(inp)
    other = [t for t in inp.tds_credits if t.tds]
    tcs = [t for t in inp.tcs_credits if t.amount]
    salary_tds = sum(r["TotalTDSSal"] for r in salary)
    other_tds = sum(rupees(t.tds) for t in other)
    tcs_total = sum(rupees(t.amount) for t in tcs)
    year = str(_fy_start(inp))

    if form == "ITR-1":
        names = ("TDSonSalaries", "TDSonOthThanSals", "TaxPayments")
        other_key = "TDSonOthThanSal"
        other_rows = [
            {
                "EmployerOrDeductorOrCollectDetl": _party(t.tan, t.deductor_name),
                "TDSSection": TDS_SECTIONS[_section(t.section)][0],
                "AmtForTaxDeduct": rupees(t.gross_amount),
                "DeductedYr": year,
                "TotTDSOnAmtPaid": rupees(t.tds),
                "ClaimOutOfTotTDSOnAmtPaid": rupees(t.tds),
            }
            for t in other
        ]
        tcs_rows = [
            {
                "EmployerOrDeductorOrCollectDetl": _party(t.tan, t.collector_name),
                "AmtTaxCollected": rupees(t.amount), "CollectedYr": year,
                "TotalTCS": rupees(t.amount), "AmtTCSClaimedThisYear": rupees(t.amount),
            }
            for t in tcs
        ]
    else:
        names = ("ScheduleTDS1", "ScheduleTDS2", "ScheduleIT")
        other_key = "TDSOthThanSalaryDtls"
        other_rows = [
            {
                "TDSCreditName": "S",
                "TANOfDeductor": t.tan.strip().upper(),
                "TDSSection": TDS_SECTIONS[_section(t.section)][0],
                "TaxDeductCreditDtls": {
                    "TaxDeductedOwnHands": rupees(t.tds), "TaxClaimedOwnHands": rupees(t.tds),
                },
                "GrossAmount": rupees(t.gross_amount),
                "HeadOfIncome": TDS_SECTIONS[_section(t.section)][1],
                "AmtCarriedFwd": 0,
            }
            for t in other
        ]
        tcs_rows = [
            {
                "TCSCreditOwner": "1",
                "EmployerOrDeductorOrCollectTAN": t.tan.strip().upper(),
                "TCSCurrFYDtls": {"TCSAmtCollOwnHand": rupees(t.amount)},
                "TCSClaimedThisYearDtls": {"TCSAmtCollOwnHand": rupees(t.amount)},
                "AmtCarriedFwd": 0,
            }
            for t in tcs
        ]

    challan_total = sum(r["Amt"] for r in challans)
    blocks = {
        names[0]: _block(salary, "TDSonSalary", "TotalTDSonSalaries", salary_tds),
        names[1]: _block(other_rows, other_key, "TotalTDSonOthThanSals", other_tds),
        names[2]: _block(challans, "TaxPayment", "TotalTaxPayments", challan_total),
        "ScheduleTCS": _block(tcs_rows, "TCS", "TotalSchTCS", tcs_total),
    }
    # Paid within the year = advance tax; after it = self-assessment tax.
    year_end = f"{_fy_start(inp) + 1}-03-31"
    advance = sum(r["Amt"] for r in challans if r["DateDep"] <= year_end)
    paid = {
        "AdvanceTax": advance,
        "TDS": salary_tds + other_tds,
        "TCS": tcs_total,
        "SelfAssessmentTax": challan_total - advance,
    }
    paid["TotalTaxesPaid"] = sum(paid.values())
    return {k: v for k, v in blocks.items() if v}, paid
