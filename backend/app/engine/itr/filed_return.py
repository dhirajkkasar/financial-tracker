"""Read an officially filed ITR-1 / ITR-2 JSON.

Only what outlives the year is taken: identity, contacts, bank accounts and the
losses carried forward. Income, gains and tax credits belong to the filed year.
Messages never quote the file's values, which are personal.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

from app.engine.itr import assets_liabilities
from app.engine.itr.ay import ay_to_fy
from app.engine.itr.schedule_cfl import _BLOCK_KEYS, MAX_CARRY_YEARS


@dataclass(frozen=True)
class FiledLoss:
    fy_label: str
    loss_type: str                  # "STCL" | "LTCL"
    remaining: float                # still available after this return
    date_of_filing: str | None
    expires_fy_label: str


@dataclass
class FiledReturn:
    form: str                       # "ITR1" | "ITR2"
    ay_label: str
    fy_label: str
    pan: str
    document: dict
    identity: dict                  # a partial ReturnInput
    losses: list[FiledLoss]
    filed_on: str | None = None
    revised: bool = False
    warnings: list[str] = field(default_factory=list)


def parse_filed_return(raw: bytes) -> FiledReturn:
    try:
        doc = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("This file is not valid JSON. Choose the .json file, not the PDF") from exc
    itr = doc.get("ITR") if isinstance(doc, dict) else None
    if not isinstance(itr, dict) or not itr:
        raise ValueError("This is not an ITR JSON file")
    form = next((f for f in ("ITR1", "ITR2") if isinstance(itr.get(f), dict)), None)
    if form is None:
        raise ValueError("Only ITR-1 and ITR-2 returns can be imported")
    body = itr[form]
    try:
        year = int(body[f"Form_{form}"]["AssessmentYear"])
        ay_label = f"{year}-{str(year + 1)[-2:]}"
        warnings: list[str] = []
        fy_label = ay_to_fy(ay_label)
        facts = _identity(body, form) | {"employers": _employers(body)}
        if al := body.get("ScheduleAL"):
            facts["assets_liabilities"] = assets_liabilities.from_filed(al, fy_label)
        return FiledReturn(
            form=form, ay_label=ay_label, fy_label=fy_label,
            pan=_personal(body, form)["PAN"], document=doc, identity=facts,
            losses=_losses(body.get("ScheduleCFL") or {}, year, _filed_on(body), warnings),
            filed_on=_filed_on(body), revised=_status(body, form).get("ReturnFileSec") == 17, warnings=warnings,
        )
    except (KeyError, TypeError, AttributeError, ValueError) as exc:
        raise ValueError("Could not read this return: parts of it are missing or malformed") from exc


def _personal(body: dict, form: str) -> dict:
    return body["PersonalInfo"] if form == "ITR1" else body["PartA_GEN1"]["PersonalInfo"]


def _status(body: dict, form: str) -> dict:
    return body["FilingStatus"] if form == "ITR1" else body["PartA_GEN1"]["FilingStatus"]


def _employers(body: dict) -> list[dict]:
    return [
        {
            "tan": s["TANofEmployer"], "address": a.get("AddrDetail", ""),
            "city": a.get("CityOrTownOrDistrict", ""), "state_code": a.get("StateCode", ""), "pin": a.get("PinCode"),
        }
        for s in (body.get("ScheduleS") or {}).get("Salaries") or []
        if s.get("TANofEmployer") and (a := s.get("AddressDetail"))
    ]


def _filed_on(body: dict) -> str | None:
    return (body.get("Verification") or {}).get("Date")


def _identity(body: dict, form: str) -> dict:
    personal = _personal(body, form)
    status = _status(body, form)
    refund = body["Refund"] if form == "ITR1" else body["PartB_TTI"]["Refund"]
    name, addr = personal["AssesseeName"], personal["Address"]
    verification = body["Verification"]
    signer = verification["Declaration"]
    parts = [name.get(k, "") for k in ("FirstName", "MiddleName", "SurNameOrOrgName")]
    is_huf = personal.get("Status") == "H"
    out = {
        "name": " ".join(p for p in parts if p),
        "first_name": "" if is_huf else parts[0],
        "middle_name": "" if is_huf else parts[1],
        "last_name": "" if is_huf else parts[2],
        "dob": personal.get("DOB"),
        "aadhaar": personal.get("AadhaarCardNo", ""),
        "residential_status": status.get("ResidentialStatus", "RES"),
        "residence_condition": status.get("ConditionsResStatus", ""),
        "company_director": status.get("CompDirectorPrvYrFlg") == "Y",
        "unlisted_shares": status.get("HeldUnlistedEqShrPrYrFlg") == "Y",
        "regime": "old" if status.get("OptOutNewTaxRegime") == "Y" else "new",
        "address": {
            "line1": addr.get("ResidenceNo", ""), "building": addr.get("ResidenceName", ""),
            "road": addr.get("RoadOrStreet", ""), "line2": addr.get("LocalityOrArea", ""),
            "city": addr.get("CityOrTownOrDistrict", ""), "state_code": addr.get("StateCode", ""),
            "pin": addr.get("PinCode"), "country_code": addr.get("CountryCode", "91"),
            "mobile": str(addr.get("MobileNo") or ""), "email": addr.get("EmailAddress", ""),
        },
        "bank_accounts": [
            {
                "bank_name": b.get("BankName", ""), "account_number": b.get("BankAccountNo", ""),
                "ifsc": b.get("IFSCCode", ""),
                "account_type": {"SB": "SBA", "CGAS": "OTH"}.get(b.get("AccountType"), b.get("AccountType", "SBA")),
                "is_refund_account": b.get("UseForRefund") == "true",
            }
            for b in (refund.get("BankAccountDtls") or {}).get("AddtnlBankDetails") or []
        ],
        "verification": {
            "father_name": signer.get("FatherName", ""),
            "place": verification.get("Place", ""),
        },
    }
    if is_huf:     # someone else signs: the Karta
        out["verification"].update(name=signer.get("AssesseeVerName", ""), pan=signer.get("AssesseeVerPAN", ""))
    return out


def _label(start: int) -> str:
    return f"{start}-{str(start + 1)[-2:]}"


def _losses(cfl: dict, ay_year: int, filed_on: str | None, warnings: list[str]) -> list[FiledLoss]:
    """What is left of each year's loss after this return's set-off, oldest used first."""
    def summary(key: str) -> dict:
        return (cfl.get(key) or {}).get("LossSummaryDetail") or {}

    out: list[FiledLoss] = []
    closing = summary("TotalLossCFSummary")
    for loss_type, cell in (("STCL", "TotalSTCGPTILossCF"), ("LTCL", "TotalLTCGPTILossCF")):
        used = summary("AdjTotBFLossInBFLA").get(cell, 0)
        rows = []
        for index in sorted(_BLOCK_KEYS, reverse=True):
            # Each year's block wraps its figures in one differently named object.
            for detail in (cfl.get(_BLOCK_KEYS[index]) or {}).values():
                rows.append((ay_year - index - 1, detail.get(cell, 0), detail.get("DateOfFiling")))
        rows.append((ay_year - 1, summary("CurrentAYloss").get(cell, 0), filed_on))
        total = 0
        for start, amount, day in rows:
            take = min(used, amount) if start != ay_year - 1 else 0
            used -= take
            left = amount - take
            total += left
            if left > 0:
                out.append(FiledLoss(_label(start), loss_type, float(left), day, _label(start + MAX_CARRY_YEARS)))
        if abs(total - closing.get(cell, 0)) > 1:
            warnings.append(
                f"The {'short' if loss_type == 'STCL' else 'long'}-term losses in this return do not add up "
                "to its own carried-forward total; check them before using them"
            )
    if closing.get("TotalHPPTILossCF") or closing.get("OthSrcLossRaceHorseCF"):
        warnings.append(
            "This return also carries a house property or race-horse loss, which this app cannot carry forward"
        )
    return out
