"""EPF tax strategy: interest on own contributions above Rs 2.5L a year is taxed at slab (Rule 9D).

The limit is Rs 5L in a year without an employer contribution. The arithmetic is in `engine/epf_interest.py`; the
rate comes from the interest_rates table. A year counts once its interest is credited. Transfers from an old
employer are not new contributions, and a taxable part they may contain is not known here. The employer's share, EPS
and withdrawals within 5 years are out of scope. Interest is gross: TDS is tax already paid, not a deduction.
"""
from __future__ import annotations

from datetime import date

from app.engine.epf_interest import FIRST_YEAR, EPFYear, taxable_interest
from app.models.interest_rate import InstrumentType
from app.repositories.unit_of_work import UnitOfWork
from app.services.tax.strategies.base import AssetTaxGainsResult, TaxGainsStrategy


class EPFTaxGainsStrategy(TaxGainsStrategy):
    def compute(self, asset, uow: UnitOfWork, fy: str,
                fy_start: date, fy_end: date) -> AssetTaxGainsResult:
        years = self._years(uow.transactions.list_by_asset(asset.id), uow, fy_start.year)
        taxable = taxable_interest(years)
        return AssetTaxGainsResult(
            asset_id=asset.id, asset_name=asset.name,
            asset_type=asset.asset_type.value, asset_class=asset.asset_class.value,
            st_gain=taxable, lt_gain=0.0,
            has_slab=taxable > 0,
            ltcg_exempt_eligible=False, ltcg_slab=True,
        )

    @staticmethod
    def _years(txns, uow: UnitOfWork, last: int) -> list[EPFYear]:
        years: dict[int, EPFYear] = {}
        for start in range(FIRST_YEAR, last + 1):
            rate = uow.interest_rates.get_applicable(InstrumentType.EPF, date(start, 4, 1))
            if rate is None:
                raise ValueError(f"no EPF interest rate on record for FY {start}")
            years[start] = EPFYear(rate_pct=rate.rate_pct)
        for t in txns:
            year = years.get(t.date.year if t.date.month >= 4 else t.date.year - 1)
            if year is None:
                continue
            kind, notes, amount = t.type.value, t.notes or "", abs(t.amount_inr) / 100
            if kind == "CONTRIBUTION" and notes == "Employee Share":
                month = (t.date.month - 4) % 12
                year.contributions[month] = year.contributions.get(month, 0.0) + amount
            elif kind == "CONTRIBUTION" and notes == "Employer Share":
                year.employer_pays = True
            elif kind == "INTEREST" and notes == "Employee Interest":
                year.interest_credited += amount
            elif kind == "INTEREST" and notes == "TDS Deduction":
                year.tds += amount
        return list(years.values())
