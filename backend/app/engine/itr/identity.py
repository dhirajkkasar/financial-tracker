"""Who the taxpayer is: what a return must state, and how both forms state it.

``missing_facts`` is the gate that keeps the builders' schema placeholders out of a
real file: a return with any of these outstanding may be drafted but not generated.
"""
from __future__ import annotations

import re
from datetime import date

from app.schemas.itr_models import BankAccountIn, ReturnInput

_PAN = re.compile(r"[A-Z]{5}\d{4}[A-Z]")
_IFSC = re.compile(r"[A-Z]{4}0[A-Z0-9]{6}")
_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")

# Our account types -> the schema's codes (it has none for NRE).
_ACCOUNT_CODES = {"SBA": "SB", "NRE": "OTH"}


def _digits(value: str | None) -> str:
    return re.sub(r"\D", "", value or "")


def _is_date(value: str | None) -> bool:
    try:
        return bool(value) and bool(date.fromisoformat(value))
    except ValueError:
        return False


def _is_state(code: str) -> bool:
    return code.strip().isdigit() and 1 <= int(code) <= 37


def missing_facts(inp: ReturnInput) -> list[str]:
    """What the user still has to supply, in words."""
    a, out = inp.address, []

    def need(ok: object, what: str) -> None:
        if not ok:
            out.append(f"Enter {what}")

    need(_PAN.fullmatch(inp.pan.strip().upper()), "a valid PAN")
    need(inp.full_name, "the taxpayer's name as on the PAN card")
    need(_is_date(inp.dob), "the date of birth (for an HUF, the date it was formed)")
    if not inp.is_huf and inp.residential_status == "RES":
        need(len(_digits(inp.aadhaar)) == 12, "the 12-digit Aadhaar number")
    need(inp.residential_status != "NOR" or inp.residence_condition, "why you are resident but not ordinarily resident")
    need(a.line1.strip() and a.line2.strip(), "the address: flat or house, and area")
    need(a.city.strip(), "the city or district")
    need(_is_state(a.state_code), "the state")
    need(a.pin and re.fullmatch(r"[1-9]\d{5}", str(a.pin)), "the 6-digit PIN code")
    need(len(_digits(a.mobile)) >= 10, "a 10-digit mobile number")
    need(_EMAIL.fullmatch((a.email or "").strip()), "an email address")
    need(inp.verification.get("father_name"),
         "the Karta's father's name" if inp.is_huf else "the father's name")
    if inp.is_huf:
        need(inp.verification.get("name") and _PAN.fullmatch(inp.verification.get("pan", "")),
             "the name and own PAN of the Karta, who signs the HUF's return")

    need(inp.bank_accounts, "at least one bank account")
    for i, b in enumerate(inp.bank_accounts, 1):
        need(b.bank_name.strip() and b.account_number.strip(), f"the bank name and account number of bank account {i}")
        need(_IFSC.fullmatch(b.ifsc.strip().upper()), f"a valid IFSC for bank account {i}")
    if inp.bank_accounts:
        need(any(b.is_refund_account for b in inp.bank_accounts), "which bank account should get a refund")
    return out


# ── the same facts, in the forms' shape ───────────────────────────────────────

def assessee_name(inp: ReturnInput) -> dict:
    if inp.is_huf or not inp.last_name.strip():
        return {"SurNameOrOrgName": inp.full_name or "NA"}
    name = {"FirstName": inp.first_name.strip(), "MiddleName": inp.middle_name.strip(),
            "SurNameOrOrgName": inp.last_name.strip()}
    return {k: v for k, v in name.items() if v}


def optional_cells(inp: ReturnInput) -> tuple[dict, dict]:
    """``(PersonalInfo cells, Address cells)`` the schema allows but does not require."""
    a = inp.address
    personal = {"AadhaarCardNo": _digits(inp.aadhaar)} if inp.aadhaar and not inp.is_huf else {}
    address = {"ResidenceName": a.building.strip(), "RoadOrStreet": a.road.strip(), "PinCode": a.pin}
    return personal, {k: v for k, v in address.items() if v}


def residence_condition(inp: ReturnInput) -> str:
    """Which test of section 6 the taxpayer meets. Most residents spent 182 days in India."""
    return "" if inp.is_huf else inp.residence_condition or {"RES": "1", "NRI": "5"}.get(inp.residential_status, "")


def same_second_address(personal: dict) -> dict:
    """The forms ask for a second address; ours is always the first one again."""
    cells = ("ResidenceNo", "ResidenceName", "RoadOrStreet", "LocalityOrArea", "CityOrTownOrDistrict", "StateCode",
             "CountryCode", "PinCode")
    return {"SecondaryAdd": "Y", "AlternateAddress": {k: v for k, v in personal["Address"].items() if k in cells}}


def notes(inp: ReturnInput) -> list[str]:
    return [f"You answered yes to {what}: add the details in the official utility after importing the file"
            for yes, what in ((inp.company_director, "being a company director"),
                              (inp.unlisted_shares, "holding unlisted shares")) if yes]


def bank_rows(accounts: list[BankAccountIn]) -> list[dict]:
    return [
        {
            "IFSCCode": b.ifsc.strip().upper(),
            "BankName": b.bank_name.strip(),
            "BankAccountNo": b.account_number.strip(),
            "AccountType": _ACCOUNT_CODES.get(b.account_type, b.account_type),
            "UseForRefund": "true" if b.is_refund_account else "false",
        }
        for b in accounts
    ]
