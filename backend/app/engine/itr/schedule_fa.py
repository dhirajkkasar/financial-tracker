"""Schedule FA (foreign assets) — pure builder.

The Common Offline Utility identifies a foreign jurisdiction by the Income Tax
Department's own numeric country code (``CountryCodeExcludingIndia``). Those are
mostly international dialing codes, with exceptions that matter: the United States
is ``"2"`` because ``"1"`` is Canada. A wrong-but-valid code passes schema
validation, so names and codes are read from the list in the bundled schema.

Schedule FA reports the **calendar year** that ends within the financial year, so
an FY 2025-26 return covers 2025-01-01 .. 2025-12-31.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache

from app.engine.itr.schema_loader import load_itr_schema

# Everyday names -> the official list's spelling.
_ALIASES: dict[str, str] = {
    "CZECH REPUBLIC": "CZECHIA",
    "RUSSIA": "RUSSIAN FEDERATION",
    "SOUTH KOREA": "KOREA (REPUBLIC OF)",
    "UNITED KINGDOM": "UNITED KINGDOM OF GREAT BRITAIN AND NORTHERN IRELAND",
    "UNITED STATES": "UNITED STATES OF AMERICA",
    "US": "UNITED STATES OF AMERICA",
    "USA": "UNITED STATES OF AMERICA",
    "VIETNAM": "VIET NAM",
}

DEFAULT_NATURE = "LISTED FOREIGN COMPANY"
DEFAULT_ADDRESS = "NA"
DEFAULT_ZIP = "NA"


def _r(x: float) -> int:
    return int(Decimal(str(x or 0)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _zip(code: str) -> str:
    """The form takes 8 characters, so a US ZIP+4 (98109-5210) is filed as its first five digits."""
    code = (code or "").strip()
    return re.sub(r"^(\d{5})-?\d{4}$", r"\1", code) or DEFAULT_ZIP


def calendar_year_window(fy_label: str) -> tuple[date, date]:
    """Schedule FA's reporting window: the calendar year ending within the FY."""
    year = int(str(fy_label).split("-")[0])
    return date(year, 1, 1), date(year, 12, 31)


@lru_cache(maxsize=None)
def _country_codes(ay_label: str) -> dict[str, str]:
    """Official name -> code, read from the bundled schema's own description."""
    node = load_itr_schema(ay_label, "ITR-2")["definitions"]["CountryCodeExcludingIndia"]
    allowed = set(node["enum"])
    codes = {}
    for entry in node["description"].split(";"):
        code, _, name = entry.partition(":")
        if code.strip() in allowed:
            codes[" ".join(name.split()).upper()] = code.strip()
    return codes


def canonical_country_name(name: str, *, ay_label: str = "2026-27") -> str:
    """The official spelling to put in ``CountryName``."""
    key = " ".join((name or "").split()).upper()
    key = _ALIASES.get(key, key)
    if key not in _country_codes(ay_label):
        raise ValueError(
            f"Unsupported foreign country {name!r} — use the name from the ITR country list"
        )
    return key


def country_code(name: str, *, ay_label: str = "2026-27") -> str:
    """The ITD country code. Mostly dialing codes, but not always: the USA is 2."""
    return _country_codes(ay_label)[canonical_country_name(name, ay_label=ay_label)]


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
            "CountryName": canonical_country_name(row.country, ay_label=ay_label),
            "CountryCodeExcludingIndia": country_code(row.country, ay_label=ay_label),
            "NameOfEntity": row.entity or "NA",
            "AddressOfEntity": row.address or DEFAULT_ADDRESS,
            "ZipCode": _zip(row.zip_code),
            "NatureOfEntity": row.nature or DEFAULT_NATURE,
            "InterestAcquiringDate": row.acquire_date or f"{calendar_year}-01-01",
            "InitialValOfInvstmnt": _r(row.initial),
            "PeakBalanceDuringPeriod": _r(row.peak),
            "ClosingBalance": _r(row.closing),
            "TotGrossAmtPaidCredited": _r(row.gross_paid),
            "TotGrossProceeds": _r(row.gross_proceeds),
        })
    return {"DtlsForeignEquityDebtInterest": details}
