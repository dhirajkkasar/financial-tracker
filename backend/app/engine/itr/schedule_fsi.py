"""Schedule FSI + Schedule TR1 — foreign income and the tax credit on it.

Foreign income is disclosed country-wise in **Schedule FSI** and the credit for
tax already paid abroad (s.90/90A/91) is claimed in **Schedule TR1**. The credit
is capped by both the foreign tax and the Indian tax attributable to that income
— never more than what India charges on it.

Relief is the *same* figure in three places, so they always tie: the per-country
``TaxReliefinInd`` (FSI), the ``TaxReliefOutsideIndia`` (TR1) and the
``TaxRelief`` deduction in Part B-TTI.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from app.engine.itr.schedule_fa import canonical_country_name, country_code

_RELIEF_SECTIONS = ("90", "90A", "91")


def _r(x: float) -> int:
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


@dataclass
class ForeignIncomeRow:
    """One country's foreign income and the tax paid on it, in INR."""

    country: str
    tin: str = "NA"                 # foreign tax identification number
    dividends: float = 0.0          # foreign dividend income (slab)
    tax_paid_abroad: float = 0.0    # tax already paid in the foreign country
    tax_payable_inr: float = 0.0    # Indian tax attributable to this income
    relief_section: str = "90"      # 90 (DTAA) / 90A / 91 (no DTAA)
    # The credit *actually allowed* for this country. Left unset it is the lower of
    # the two taxes; the assembler sets it when the whole-liability cap bites (e.g.
    # the s.87A rebate already wiped out the Indian tax), so FSI, TR1 and Part B-TTI
    # all report one figure.
    relief_inr: float | None = None


def relief_for(row: ForeignIncomeRow) -> float:
    """The s.90/90A/91 credit: the lower of foreign tax and the Indian tax."""
    if row.relief_inr is not None:
        return max(0.0, row.relief_inr)
    return min(max(0.0, row.tax_paid_abroad), max(0.0, row.tax_payable_inr))


def _validate_section(section: str) -> str:
    if section not in _RELIEF_SECTIONS:
        raise ValueError(
            f"Unsupported relief section {section!r} — expected one of {_RELIEF_SECTIONS}"
        )
    return section


def build_schedule_fsi(
    rows: list[ForeignIncomeRow], *, ay_label: str = "2026-27"
) -> dict | None:
    """Return a ``ScheduleFSI`` node, or ``None`` when there is nothing to report."""
    if not rows:
        return None
    details = []
    for row in rows:
        relief = _r(relief_for(row))
        other = {
            "IncFrmOutsideInd": _r(row.dividends),
            "TaxPaidOutsideInd": _r(row.tax_paid_abroad),
            "TaxPayableinInd": _r(row.tax_payable_inr),
            "TaxReliefinInd": relief,
        }
        zero = {"IncFrmOutsideInd": 0, "TaxPaidOutsideInd": 0,
                "TaxPayableinInd": 0, "TaxReliefinInd": 0}
        details.append({
            "CountryName": canonical_country_name(row.country, ay_label=ay_label),
            "CountryCodeExcludingIndia": country_code(row.country, ay_label=ay_label),
            "TaxIdentificationNo": row.tin or "NA",
            "IncFromSal": dict(zero),
            "IncFromHP": dict(zero),
            "IncCapGain": dict(zero),
            "IncOthSrc": dict(other),
            "TotalCountryWise": dict(other),
        })
    return {"ScheduleFSIDtls": details}


def build_schedule_tr1(
    rows: list[ForeignIncomeRow], *, ay_label: str = "2026-27"
) -> dict | None:
    """Return a ``ScheduleTR1`` node, or ``None`` when no credit is claimed.

    TR1 exists to claim relief, so a country with zero relief is left out — its
    foreign tax is still disclosed in Schedule FSI's ``TaxPaidOutsideInd``.
    """
    if not rows:
        return None
    details = []
    total_paid = total_relief = 0
    dtaa = non_dtaa = 0
    for row in rows:
        relief = _r(relief_for(row))
        if relief <= 0:
            continue
        section = _validate_section(row.relief_section)
        details.append({
            "CountryName": canonical_country_name(row.country, ay_label=ay_label),
            "CountryCodeExcludingIndia": country_code(row.country, ay_label=ay_label),
            "TaxIdentificationNo": row.tin or "NA",
            "TaxPaidOutsideIndia": _r(row.tax_paid_abroad),
            "TaxReliefOutsideIndia": relief,
            "ReliefClaimedUsSection": section,
        })
        total_paid += _r(row.tax_paid_abroad)
        total_relief += relief
        if section in ("90", "90A"):
            dtaa += relief
        else:
            non_dtaa += relief
    if not details:
        return None
    return {
        "ScheduleTR": details,
        "TotalTaxPaidOutsideIndia": total_paid,
        "TotalTaxReliefOutsideIndia": total_relief,
        "TaxReliefOutsideIndiaDTAA": dtaa,
        "TaxReliefOutsideIndiaNotDTAA": non_dtaa,
        "TaxPaidOutsideIndFlg": "YES",
    }
