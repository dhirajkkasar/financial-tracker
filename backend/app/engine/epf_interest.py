"""Taxable interest on an employee's own provident fund contributions (Rule 9D, from FY 2021-22). Pure functions."""
from __future__ import annotations

from dataclasses import dataclass, field

FIRST_YEAR = 2021               # contributions before April 2021 are never in the taxable account
LIMIT = 250_000.0
LIMIT_WITHOUT_EMPLOYER = 500_000.0


@dataclass
class EPFYear:
    """One financial year. Months count from April = 0; amounts in INR."""
    rate_pct: float
    contributions: dict[int, float] = field(default_factory=dict)
    employer_pays: bool = False
    interest_credited: float = 0.0      # on the employee's whole balance; 0 until EPFO credits it
    tds: float = 0.0


def taxable_interest(years: list[EPFYear]) -> float:
    """Interest of the last of these consecutive years on the taxable account.

    Whatever is contributed above the year's limit goes into that account and stays there, with its interest and
    less the TDS on it. Interest runs on each month's opening balance, as EPFO computes it.
    """
    balance = interest = 0.0
    for year in years:
        limit = LIMIT if year.employer_pays else LIMIT_WITHOUT_EMPLOYER
        paid = added = product = 0.0
        for month, amount in sorted(year.contributions.items()):
            excess = max(0.0, paid + amount - limit) - max(0.0, paid - limit)
            paid += amount
            added += excess
            product += excess * (11 - month)
        interest = (balance * 12 + product) * year.rate_pct / 1200
        interest = min(interest, max(0.0, year.interest_credited))
        balance += added + interest - year.tds
    return interest
