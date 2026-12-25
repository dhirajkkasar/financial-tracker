"""The pre-filled JSON a taxpayer downloads for the department's own utility.

It holds what the department already knows: identity, bank accounts, salary, tax
deducted and paid, interest, dividends, and losses brought forward. It fills the
blanks of a return and is kept beside it, so that every difference can be shown.
Capital gains, provident fund interest and foreign shares are not in it.

Most keys are null in a real file, and which ones varies. Only cells seen in a real
file are read; a filled block that is not understood is a note, never a guess.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import date

from app.engine.itr.ay import ay_to_fy
from app.engine.itr.schedule_cfl import MAX_CARRY_YEARS
from app.engine.itr.schedule_taxes_paid import TDS_SECTIONS, challan_key, section_key
from app.schemas.itr_models import (
    AddressIn, BankAccountIn, BroughtForwardLossIn, ChallanIn, FilingIn, Form16SummaryIn, PrefillIn, ReturnInput,
    TdsCreditIn,
)

_SECTIONS = {code: printed for printed, (code, _) in TDS_SECTIONS.items()} | {"2AA": "192A"}
_INCOME = {"SAV": "savings_interest", "IFD": "deposit_interest", "OTH": "other_interest", "TAX": "refund_interest",
           "DIV": "dividends"}
# What the file reports -> the cell of the return it fills.
CELLS = {
    "savings_interest": "savings_interest",
    "deposit_interest": "term_deposit_interest_override",
    "other_interest": "other_interest",
    "refund_interest": "interest_on_it_refund",
    "dividends": "dividends",
}
_ACCOUNTS = {"SB": "SBA", "CA": "CA", "CC": "CC", "OD": "OD", "NRO": "NRO"}
_NOT_READ = {
    ("form26as", "tcs"): "tax collected at source (TCS)",
    ("form26as", "scheduleTCS"): "tax collected at source (TCS)",
    ("form26as", "tdsOnOthThanSal26QC"): "tax deducted on property or rent",
}


@dataclass
class PrefillFile:
    pan: str
    ay_label: str | None            # None when the file does not say
    identity: dict                  # a partial ReturnInput
    figures: PrefillIn
    filing: FilingIn | None = None  # set when a return was already filed
    warnings: list[str] = field(default_factory=list)


def _get(node, *path):
    for key in path:
        node = node.get(key) if isinstance(node, dict) else None
    return node


def _rows(node, *path) -> list[dict]:
    found = _get(node, *path)
    return [r for r in found if isinstance(r, dict)] if isinstance(found, list) else []


def _amount(value) -> float:
    return max(0.0, float(value or 0))


def _text(value) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _pin(value) -> int | None:
    return int(value) if re.fullmatch(r"[1-9]\d{5}", _text(value)) else None


def _day(value) -> str:
    try:
        return date.fromisoformat(_text(value)[:10]).isoformat()
    except ValueError:
        return ""


def parse_prefill(raw: bytes) -> PrefillFile:
    """Raises ``ValueError`` with a message that never quotes the file."""
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("This file is not valid JSON. Choose the pre-filled .json file") from exc
    if isinstance(doc, dict) and "ITR" in doc:
        raise ValueError("This is a finished return, not the pre-filled file. Add it as a filed return instead")
    pan = _text(_get(doc, "personalInfo", "pan")).upper()
    if not pan or not isinstance(doc, dict) or not {"form26as", "insights"} & set(doc):
        raise ValueError("This is not the tax department's pre-filled JSON file")
    warnings = [f"The file also has {what}, which is not read from it: add it by hand"
                for path, what in _NOT_READ.items() if _get(doc, *path)]
    try:
        ay_label = _assessment_year(doc)
        return PrefillFile(
            pan=pan, ay_label=ay_label, identity=_identity(doc),
            figures=PrefillIn(
                salary=_salary(doc), tds=_tds(doc), challans=_challans(doc), **_income(doc),
                losses=_losses(doc, warnings), has_losses=bool(_get(doc, "scheduleCFL")), deductions=_deductions(doc),
            ),
            filing=_filing(doc), warnings=warnings,
        )
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Could not read this pre-filled file: parts of it are malformed") from exc


def _assessment_year(doc: dict) -> str | None:
    for row in _rows(doc, "incDeductionsOthIncCPC"):
        if re.fullmatch(r"20\d\d", _text(row.get("itrAy"))):
            return _label(int(row["itrAy"]))
    if day := _day(_get(doc, "filingStatus", "origRetFiledDate")):       # a return is filed within its assessment year
        filed = date.fromisoformat(day)
        return _label(filed.year if filed.month >= 4 else filed.year - 1)
    return None


def _label(start: int) -> str:
    return f"{start}-{str(start + 1)[-2:]}"


def _identity(doc: dict) -> dict:
    p = doc["personalInfo"]
    a, name = p.get("address") or {}, p.get("assesseeName") or {}
    is_huf = _text(p.get("pan")).upper()[3:4] == "H"
    parts = [_text(name.get(k)) for k in ("firstName", "middleName", "surNameOrOrgName")]
    aadhaar = _text(p.get("aadhaarCardNo"))
    verification = {"father_name": _text(p.get("fatherName"))}
    if is_huf:          # the Karta signs
        verification |= {"name": _text(p.get("assesseeVerName")), "pan": _text(p.get("assesseVerPan")).upper()}
    return {
        "name": " ".join(x for x in parts if x),
        **({} if is_huf else dict(zip(("first_name", "middle_name", "last_name"), parts))),
        "dob": _day(_get(p, "orgFirmInfo", "DateOFFormOrIncorp") if is_huf else p.get("dob")) or None,
        "aadhaar": aadhaar if re.fullmatch(r"\d{12}", aadhaar) else "",       # usually scrambled
        "address": AddressIn(
            line1=_text(a.get("residenceNo")), building=_text(a.get("residenceName")), road=_text(a.get("roadOrStreet")),
            line2=_text(a.get("localityOrArea")), city=_text(a.get("cityOrTownOrDistrict")),
            state_code=_text(a.get("stateCode")), pin=_pin(a.get("pinCode")), country_code=_text(a.get("countryCode")) or "91",
            mobile=_text(a.get("mobileNo")) or None, email=_text(a.get("emailAddress")) or None,
        ).model_dump(),
        "bank_accounts": [
            BankAccountIn(
                bank_name=_text(b.get("bankName")), account_number=_text(b.get("bankAccountNo")),
                ifsc=_text(b.get("ifsccode")).upper(), account_type=_ACCOUNTS.get(b.get("AccountType"), "OTH"),
                is_refund_account=_text(b.get("useForRefund")).lower() == "true",
            ).model_dump()
            for block in _rows(doc, "bankAccountDtls") for b in _rows(block, "addtnlBankDetails") if b.get("bankAccountNo")
        ],
        "verification": {k: v for k, v in verification.items() if v},
    }


def _salary(doc: dict) -> list[Form16SummaryIn]:
    tax: dict[str, float] = {}
    jobs: dict[str, Form16SummaryIn] = {}
    for row in _rows(doc, "form26as", "tdsOnSalaries", "tdsOnSalary"):
        who = row.get("employerOrDeductorOrCollectDetl") or {}
        tan = _text(who.get("tan")).upper()
        tax[tan] = tax.get(tan, 0.0) + _amount(row.get("totalTDSSal"))
        jobs[tan] = Form16SummaryIn(employer_name=_text(who.get("employerOrDeductorOrCollecterName")), employer_tan=tan,
                                    gross_salary=_amount(row.get("incChrgSal")), source="prefill")
    reported = (_rows(doc, "form24q", "salaries", "salary") or _rows(doc, "insights", "salaries", "salary"))
    for row in reported:
        pay, where = row.get("salarys") or {}, row.get("addressDetail") or {}
        perquisites, profits = _amount(pay.get("valueOfPerquisites")), _amount(pay.get("profitsinLieuOfSalary"))
        tan = _text(row.get("tanOfEmployer")).upper()
        jobs[tan] = Form16SummaryIn(
            employer_name=_text(row.get("nameOfEmployer")), employer_tan=tan,
            employer_address=_text(where.get("addDetail")), employer_city=_text(where.get("cityOrTownOrDistrict")),
            employer_state_code=_text(where.get("stateCode")), employer_pin=_pin(where.get("pinCode")),
            gross_salary=_amount(pay.get("salary")) + perquisites + profits, perquisites=perquisites, profits_in_lieu=profits,
            # The only state-wide cell; with two employers it cannot be split between them
            professional_tax=_amount(_get(doc, "form24q", "incomeDeductions", "professionalTaxUs16Iii")) if len(reported) == 1 else 0,
            source="prefill",
        )
    for tan, job in jobs.items():
        job.tds = tax.get(tan, 0.0)
    return [j for j in jobs.values() if j.gross_salary or j.tds]


def _tds(doc: dict) -> list[TdsCreditIn]:
    rows: dict[tuple[str, str], TdsCreditIn] = {}
    for r in _rows(doc, "form26as", "tdsOnOthThanSals", "tdSonOthThanSal"):
        who, code = r.get("employerOrDeductorOrCollectDetl") or {}, _text(r.get("sectionCode")).upper()
        tan, section = _text(who.get("tan")).upper(), _SECTIONS.get(code, code)
        row = rows.setdefault((tan, section), TdsCreditIn(
            deductor_name=_text(who.get("employerOrDeductorOrCollecterName")), tan=tan, section=section, source="prefill"))
        row.gross_amount += _amount(r.get("grossAmount"))
        row.tds += _amount(_get(r, "taxDeductCreditDtls", "taxDeductedOwnHands"))
    return [r for r in rows.values() if r.tds]


def _challans(doc: dict) -> list[ChallanIn]:
    return [
        ChallanIn(bsr_code=_text(c.get("bsrCode")).zfill(7), date=_day(c.get("dateDep")),
                  serial=_text(c.get("srlNoOfChaln")), amount=_amount(c.get("amt")))
        for c in _rows(doc, "form26as", "taxPayments", "taxPayment") if c.get("amt")
    ]


def _income(doc: dict) -> dict[str, float]:
    out = dict.fromkeys(CELLS, 0.0)
    source = _rows(doc, "form26as", "incomeDeductionsOthersInc") or _rows(doc, "insights", "incomeDeductionsOthersInc")
    for row in source:
        if name := _INCOME.get(row.get("othSrcNatureDesc")):
            out[name] += _amount(row.get("othSrcOthAmount"))
    return out


def _losses(doc: dict, warnings: list[str]) -> list[BroughtForwardLossIn]:
    out = []
    for row in _rows(doc, "scheduleCFL", "CarryFwdLossDetail"):
        ay = _text(row.get("AssessmentYear"))
        for kind, cell in (("STCL", "StcgLossCF"), ("LTCL", "LtcgLossCF")):
            if amount := _amount(row.get(cell)):
                out.append(BroughtForwardLossIn(loss_type=kind, ay_label=ay, amount=amount, filing_date=_day(row.get("DateOfFiling"))))
        if row.get("HpLossCF") or row.get("OthSrcLossRaceHorseCF"):
            warnings.append(f"The file carries a house property or race-horse loss of {ay}, which this app cannot use")
    return out


def _deductions(doc: dict) -> dict[str, float]:
    """The employer's report only. ``insights`` offers 80TTB to people under 60."""
    claimed = _get(doc, "form24q", "usrDeductUndChapVIAType") or {}
    out = {f"Section{k.removeprefix('section')}": _amount(v) for k, v in claimed.items() if k.startswith("section") and v}
    return {k: v for k, v in out.items() if k not in ("Section80TTA", "Section80TTB")}     # worked out from the interest


def _filing(doc: dict) -> FilingIn | None:
    status = doc.get("filingStatus") or {}
    receipt = _text(status.get("receiptNo"))
    if status.get("returnFileSec") != 17 or not re.fullmatch(r"\d{15}", receipt):
        return None
    return FilingIn(kind="revised", receipt_no=receipt, filed_on=_day(status.get("origRetFiledDate")))


# ── filling a return ─────────────────────────────────────────────────────────

def merge_prefill(inp: ReturnInput, file: PrefillFile) -> list[str]:
    """Fill the return's blanks. What was typed or read elsewhere stays, and shows as a difference."""
    notes = list(file.warnings)
    earlier, figures = inp.prefill or PrefillIn(), file.figures
    _fill_identity(inp, file.identity)

    # Salary: a Form 16 knows more, so it always wins over the row made from this file
    basic = {f.employer_tan: f.basic_salary for f in inp.salary}       # typed or from a Form 16; this file lacks it
    read = {f.employer_tan for f in inp.salary if f.source != "prefill"}
    inp.salary = [f for f in inp.salary if f.source != "prefill"] + [
        f.model_copy() for f in figures.salary if f.employer_tan not in read]
    for f in inp.salary:
        f.basic_salary = f.basic_salary if f.basic_salary is not None else basic.get(f.employer_tan)
    known = {f.employer_tan: f for f in figures.salary}
    for f in inp.salary:
        for cell in ("employer_address", "employer_city", "employer_state_code", "employer_pin"):
            if not getattr(f, cell) and f.employer_tan in known:
                setattr(f, cell, getattr(known[f.employer_tan], cell))
    if any(f.source == "prefill" for f in inp.salary):
        notes.append("Salary was filled in from this file. Add the Form 16 too: it has the exemptions and deductions")

    for name, cell in CELLS.items():
        current, reported, before = getattr(inp.other_income, cell), getattr(figures, name), getattr(earlier, name)
        if (not current or (inp.prefill and current == before)) and (reported or before):
            setattr(inp.other_income, cell, reported)

    typed = [t for t in inp.tds_credits if t.source != "prefill"]
    taken = {(t.tan.strip().upper(), section_key(t.section)) for t in typed}
    inp.tds_credits = typed + [t.model_copy() for t in figures.tds if (t.tan, t.section) not in taken]
    paid = {challan_key(c) for c in inp.challans}
    inp.challans += [c.model_copy() for c in figures.challans if challan_key(c) not in paid]

    if file.filing and inp.filing.kind != "revised":
        inp.filing = file.filing
        notes.append(f"A return was already filed for this year, on {file.filing.filed_on or 'an unknown date'}: "
                     "this one is now set to revise it")
    elif file.filing:
        inp.filing.receipt_no = inp.filing.receipt_no or file.filing.receipt_no
        inp.filing.filed_on = inp.filing.filed_on or file.filing.filed_on
    inp.prefill = figures
    return notes


def _fill_identity(inp: ReturnInput, found: dict) -> None:
    named = inp.last_name.strip()
    for cell in ("name", "dob", "aadhaar", *(() if named else ("first_name", "middle_name", "last_name"))):
        if not getattr(inp, cell) and found.get(cell):
            setattr(inp, cell, found[cell])
    if not inp.address.line1.strip():       # an address is taken whole, or half of two would be mixed
        inp.address = AddressIn(**{**found["address"], **{
            k: v for k in ("mobile", "email") if (v := getattr(inp.address, k))}})
    for cell in ("mobile", "email"):
        if not getattr(inp.address, cell):
            setattr(inp.address, cell, found["address"][cell])
    have = {b.account_number.strip().lstrip("0") for b in inp.bank_accounts}
    refund = any(b.is_refund_account for b in inp.bank_accounts)
    for row in found["bank_accounts"]:
        account = BankAccountIn(**row)
        if account.account_number.lstrip("0") not in have:
            account.is_refund_account = account.is_refund_account and not refund
            inp.bank_accounts.append(account)
    inp.verification = {**found["verification"], **{k: v for k, v in inp.verification.items() if v}}


def usable_losses(figures: PrefillIn, ay_label: str) -> list[BroughtForwardLossIn]:
    """A loss is used within eight assessment years of the one it arose in."""
    start = int(ay_label[:4])
    return [x for x in figures.losses if start - MAX_CARRY_YEARS <= int(x.ay_label[:4] or 0) < start]


def wrong_year(file: PrefillFile, ay_label: str) -> str | None:
    if file.ay_label and file.ay_label != ay_label:
        return f"This file is for FY {ay_to_fy(file.ay_label)}, but this return is for FY {ay_to_fy(ay_label)}"
    return None
