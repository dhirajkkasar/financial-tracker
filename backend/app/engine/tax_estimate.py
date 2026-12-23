"""A year's tax split over the kinds of income behind it. Uses the return's own calculation (`itr.tax_compute`).

Salary is the base: its tax is deducted by the employer, so the estimate is the tax on everything less the tax
on the salary alone. The other kinds are stacked on top of it one by one, and each is charged what it adds.
"""
from __future__ import annotations

from dataclasses import dataclass, replace

from app.engine.capital_gains import apply_setoff
from app.engine.income_tax import IncomeTaxConfig, compute_slab_tax
from app.engine.itr.tax_compute import IncomeBuckets, ItrRates, compute_return_tax

ADVANCE_TAX_FROM_INR = 10_000       # s.208: below it nothing is due before the year ends

# Slab income first, then gains with a rate of their own, in the order the unused free slab covers them
_FIELDS = {
    "rent": "other_interest", "other": "other_interest", "interest": "other_interest", "dividends": "dividends",
    "stcg_slab": "stcg_slab", "stcg_111a": "stcg_111a", "ltcg_other_12_5": "ltcg_other_12_5", "ltcg_112a": "ltcg_112a",
}


@dataclass(frozen=True)
class YearIncome:
    """``salary`` and ``slab`` (rent, other, interest, dividends) are taxable amounts; gains and losses are per bucket."""

    salary: float
    slab: dict[str, float]
    gains: dict[str, float]
    losses: dict[str, float]
    cf_stcl: float = 0.0
    cf_ltcl: float = 0.0


@dataclass(frozen=True)
class TaxEstimate:
    tax: dict[str, float]           # per kind, before the rebate, surcharge and cess included
    taxable: dict[str, float]
    rebate: float                   # negative: the other income costs the salary its rebate
    total: float
    total_income: float
    exemption_used: float           # of the yearly 112A allowance
    slab_pct: float                 # rate on the top of the slab income


def estimate_tax(income: YearIncome, config: IncomeTaxConfig, rates: ItrRates, individual: bool = True) -> TaxEstimate:
    stcg, ltcg, *_ = apply_setoff(income.gains, income.losses, income.cf_stcl, income.cf_ltcl)
    amounts = {**income.slab, **stcg, **ltcg}

    def tax_on(b: IncomeBuckets, rebate: bool):
        return compute_return_tax(b, "", config=config, rates=rates, individual=rebate, round_income=False)

    salary_only = buckets = IncomeBuckets(salary=income.salary)
    before = tax_on(buckets, rebate=False).total_tax_inr
    tax = {}
    for kind, bucket in _FIELDS.items():
        buckets = replace(buckets, **{bucket: getattr(buckets, bucket) + amounts.get(kind, 0.0)})
        after = tax_on(buckets, rebate=False).total_tax_inr
        tax[kind], before = after - before, after
    whole = tax_on(buckets, rebate=individual)
    total = whole.total_tax_inr - tax_on(salary_only, rebate=individual).total_tax_inr
    return TaxEstimate(
        tax=tax,
        taxable={**amounts, "stcg_111a": whole.stcg_111a_taxable, "ltcg_112a": whole.ltcg_112a_taxable,
                 "ltcg_other_12_5": whole.ltcg_other_taxable},
        rebate=sum(tax.values()) - total,
        total=total,
        total_income=whole.total_income,
        exemption_used=min(ltcg["ltcg_112a"], rates.ltcg_112a_exemption_inr),
        slab_pct=compute_slab_tax(whole.normal_income, config)[1],
    )
