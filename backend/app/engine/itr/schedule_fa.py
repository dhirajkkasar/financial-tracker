"""Schedule FA (foreign assets) — pure builder.

The Common Offline Utility identifies a foreign jurisdiction by the Income Tax
Department's own numeric country code (``CountryCodeExcludingIndia``) — which is
the **international dialing code**, not ISO-3166 (the United States is ``"1"``,
not ``840``). Those codes have no name→code map in the schema, so we keep an
explicit list for the jurisdictions this app supports and validate every code
against the bundled schema enum at build time: a name we do not know fails loudly
rather than emitting a guessed code the utility would reject.

Schedule FA reports the **calendar year** that ends within the financial year, so
an FY 2025-26 return covers 2025-01-01 .. 2025-12-31.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal

from app.engine.itr.schema_loader import load_itr_schema

# name -> ITD dialing code. Every code here is verified to be in the bundled
# schema enum (see tests/unit/test_itr_schedule_fa.py::test_supported_codes_are_in_the_schema_enum).
_SUPPORTED: dict[str, str] = {
    "UNITED STATES OF AMERICA": "1",
    "CANADA": "1",
    "RUSSIA": "7",
    "EGYPT": "20",
    "GREECE": "30",
    "NETHERLANDS": "31",
    "BELGIUM": "32",
    "FRANCE": "33",
    "SWITZERLAND": "41",
    "AUSTRIA": "43",
    "UNITED KINGDOM": "44",
    "DENMARK": "45",
    "SWEDEN": "46",
    "NORWAY": "47",
    "POLAND": "48",
    "GERMANY": "49",
    "BRAZIL": "55",
    "MALAYSIA": "60",
    "AUSTRALIA": "61",
    "INDONESIA": "62",
    "PHILIPPINES": "63",
    "NEW ZEALAND": "64",
    "SINGAPORE": "65",
    "THAILAND": "66",
    "JAPAN": "81",
    "SOUTH KOREA": "82",
    "VIETNAM": "84",
    "CHINA": "86",
    "TURKEY": "90",
    "PAKISTAN": "92",
    "SRI LANKA": "94",
    "NIGERIA": "234",
    "KENYA": "254",
    "LUXEMBOURG": "352",
    "IRELAND": "353",
    "FINLAND": "358",
    "CZECH REPUBLIC": "420",
    "HONG KONG": "852",
    "BANGLADESH": "880",
    "TAIWAN": "886",
    "UNITED ARAB EMIRATES": "971",
    "ISRAEL": "972",
    "QATAR": "974",
    "NEPAL": "977",
    "SAUDI ARABIA": "966",
    "KUWAIT": "965",
}

DEFAULT_NATURE = "LISTED FOREIGN COMPANY"
DEFAULT_ADDRESS = "NA"
DEFAULT_ZIP = "NA"


def _r(x: float) -> int:
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calendar_year_window(fy_label: str) -> tuple[date, date]:
    """Schedule FA's reporting window: the calendar year ending within the FY."""
    year = int(str(fy_label).split("-")[0])
    return date(year, 1, 1), date(year, 12, 31)


def _country_enum(ay_label: str) -> set[str]:
    schema = load_itr_schema(ay_label, "ITR-2")
    return set(schema["definitions"]["CountryCodeExcludingIndia"]["enum"])


def country_code(name: str, *, ay_label: str = "2026-27") -> str:
    """The ITD dialing code for a supported country name (never ISO-guessed)."""
    key = (name or "").strip().upper()
    code = _SUPPORTED.get(key)
    if code is None:
        raise ValueError(
            f"Unsupported foreign country {name!r} — add it to schedule_fa._SUPPORTED "
            f"with its ITD dialing code"
        )
    enum = _country_enum(ay_label)
    if code not in enum:
        raise ValueError(
            f"ITD country code {code!r} for {name!r} is not in the AY {ay_label} "
            f"schema enum"
        )
    return code


def canonical_country_name(name: str) -> str:
    """The upper-cased display name to put in ``CountryName``."""
    key = (name or "").strip().upper()
    if key not in _SUPPORTED:
        raise ValueError(f"Unsupported foreign country {name!r}")
    return key


@dataclass
class ForeignAssetRow:
    """One foreign equity/debt holding, in INR."""

    country: str
    entity: str
    address: str = DEFAULT_ADDRESS
    zip_code: str = DEFAULT_ZIP
    nature: str = DEFAULT_NATURE
    acquire_date: str = ""          # YYYY-MM-DD; defaults to the window's start
    initial: float = 0.0            # initial value of the investment
    peak: float = 0.0               # peak balance during the period
    closing: float = 0.0            # closing balance
    gross_paid: float = 0.0         # gross amount paid/credited
    gross_proceeds: float = 0.0     # gross proceeds from sale


def build_schedule_fa(
    rows: list[ForeignAssetRow], *, calendar_year: int, ay_label: str = "2026-27"
) -> dict | None:
    """Return a ``ScheduleFA`` node, or ``None`` when there is nothing to report."""
    if not rows:
        return None
    details = []
    for row in rows:
        details.append({
            "CountryName": canonical_country_name(row.country),
            "CountryCodeExcludingIndia": country_code(row.country, ay_label=ay_label),
            "NameOfEntity": row.entity or "NA",
            "AddressOfEntity": row.address or DEFAULT_ADDRESS,
            "ZipCode": row.zip_code or DEFAULT_ZIP,
            "NatureOfEntity": row.nature or DEFAULT_NATURE,
            "InterestAcquiringDate": row.acquire_date or f"{calendar_year}-01-01",
            "InitialValOfInvstmnt": _r(row.initial),
            "PeakBalanceDuringPeriod": _r(row.peak),
            "ClosingBalance": _r(row.closing),
            "TotGrossAmtPaidCredited": _r(row.gross_paid),
            "TotGrossProceeds": _r(row.gross_proceeds),
        })
    return {"DtlsForeignEquityDebtInterest": details}
