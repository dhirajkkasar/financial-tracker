"""Whole-return tax computation for the new and old regimes (FY 2025-26 onwards).

Composes ``engine.income_tax`` (slabs, surcharge, cess) with the special rates:

* STCG on listed equity u/s 111A @ 20%
* LTCG u/s 112A @ 12.5% on the gain above the Rs 1.25L exemption
* other LTCG @ 12.5%

Two rules the slab engine cannot express on its own, both from Finance Act 2025:

* Section 87A rebate (new regime) is computed on income *other than* gains taxed
  at special rates — salary/interest/dividends/STCG-at-slab only.
* The rebate has **marginal relief**: just above the Rs 12L threshold the rebate
  is clawed back only to the extent tax exceeds (income - Rs 12L).

Under the **old** regime (``regime="old"``) the slabs are those of the Act, the
87A rebate is the older Rs 5L / Rs 12,500 one (with no marginal relief, but able
to offset tax on special-rate gains), and Chapter VI-A deductions are allowed.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

import yaml

from app.engine.income_tax import (
    IncomeTaxConfig,
    compute_rebate_87a,
    load_income_tax_config,
)

DEFAULT_CONFIG_DIR = Path("app/config/tax_rates")


# ── Inputs / outputs ──────────────────────────────────────────────────────────

@dataclass
class IncomeBuckets:
    """Taxable income grouped by how it is charged."""

    salary: float = 0.0            # net of exemptions/standard deduction/prof. tax
    other_interest: float = 0.0    # FD/RD/savings interest — slab
    dividends: float = 0.0         # Indian dividends — slab
    foreign_dividends: float = 0.0  # foreign dividends — slab, also Schedule FSI
    stcg_slab: float = 0.0         # short-term gains not taxed at a special rate
    stcg_111a: float = 0.0         # listed-equity STCG @ 20%
    ltcg_112a: float = 0.0         # listed-equity LTCG, before the Rs 1.25L exemption
    ltcg_other_12_5: float = 0.0   # other LTCG @ 12.5%


@dataclass
class ItrTaxComputation:
    normal_income: float = 0.0
    ltcg_112a_taxable: float = 0.0
    normal_tax_inr: float = 0.0
    stcg_111a_tax_inr: float = 0.0
    ltcg_112a_tax_inr: float = 0.0
    ltcg_other_tax_inr: float = 0.0
    rebate_87a_inr: float = 0.0
    surcharge_inr: float = 0.0
    cess_inr: float = 0.0
    ftc_inr: float = 0.0           # foreign tax credit allowed (s.90/90A/91)
    total_tax_inr: float = 0.0     # net of the foreign tax credit
    chapter_via_inr: float = 0.0   # Chapter VI-A deduction allowed (old regime only)
    regime: str = "new"            # "new" (s.115BAC) or "old"


@dataclass(frozen=True)
class ItrRates:
    """Special rates + limits, config-driven per FY (defaults = FY 2025-26)."""

    stcg_111a_rate_pct: float = 20.0
    ltcg_112a_rate_pct: float = 12.5
    ltcg_other_rate_pct: float = 12.5
    ltcg_112a_exemption_inr: float = 125000.0


def load_itr_rates(fy_label: str, config_dir: Path = DEFAULT_CONFIG_DIR) -> ItrRates:
    """Read the optional ``income_tax.itr_rates`` block; fall back to defaults."""
    path = config_dir / f"{fy_label}.yaml"
    raw = yaml.safe_load(path.read_text()) if path.exists() else {}
    block = ((raw or {}).get("income_tax") or {}).get("itr_rates") or {}
    known = ItrRates.__dataclass_fields__
    return ItrRates(**{k: float(v) for k, v in block.items() if k in known})


# ── Surcharge helpers ─────────────────────────────────────────────────────────

def _surcharge_rate_and_cap(total_income: float, config: IncomeTaxConfig) -> tuple[float, float]:
    """(rate_pct, cap_pct) for the band this total income falls in."""
    rate, cap = 0.0, 15.0
    for band in config.surcharge_bands:
        if total_income > band.income_above_inr:
            rate = band.rate_pct
            cap = band.cap_pct_for_capital_gains if band.cap_pct_for_capital_gains is not None else 15.0
        else:
            break
    return rate, cap


def _rebate_87a(eligible_income: float, eligible_tax: float, config: IncomeTaxConfig) -> float:
    """New-regime 87A rebate including marginal relief (Finance Act 2025)."""
    if config.rebate_87a is None:
        return 0.0
    threshold = config.rebate_87a.income_threshold_inr
    maximum = config.rebate_87a.max_rebate_inr
    if eligible_income <= threshold:
        return min(eligible_tax, maximum)
    # Marginal relief: tax cannot exceed the amount by which income exceeds the
    # threshold, so the rebate claws back only the excess.
    excess = eligible_income - threshold
    if eligible_tax > excess:
        return min(eligible_tax - excess, eligible_tax)
    return 0.0


# ── Main computation ──────────────────────────────────────────────────────────

def compute_return_tax(
    buckets: IncomeBuckets,
    fy_label: str,
    regime: str = "new",
    config_dir: Path = DEFAULT_CONFIG_DIR,
    ftc_inr: float = 0.0,
    chapter_via_inr: float = 0.0,
) -> ItrTaxComputation:
    """Whole-return tax for a financial year under the new or old regime.

    ``chapter_via_inr`` is the total Chapter VI-A deduction. It only takes effect
    under the **old** regime (s.115BAC forgoes it) and can never exceed the income
    it is deducted from.
    """
    if regime not in ("new", "old"):
        raise ValueError(f"Unknown tax regime {regime!r} — expected 'new' or 'old'")

    config = load_income_tax_config(fy_label, config_dir, regime=regime)
    rates = load_itr_rates(fy_label, config_dir)

    gross_normal = (
        buckets.salary + buckets.other_interest + buckets.dividends
        + buckets.foreign_dividends + buckets.stcg_slab
    )
    deductions = (
        min(max(0.0, chapter_via_inr), gross_normal) if regime == "old" else 0.0
    )
    normal_income = gross_normal - deductions

    ltcg_112a_taxable = max(0.0, buckets.ltcg_112a - rates.ltcg_112a_exemption_inr)

    # Slab tax on normal income (special-rate gains are excluded from slabs).
    from app.engine.income_tax import compute_slab_tax

    normal_tax, _ = compute_slab_tax(normal_income, config)

    stcg_111a_tax = buckets.stcg_111a * rates.stcg_111a_rate_pct / 100.0
    ltcg_112a_tax = ltcg_112a_taxable * rates.ltcg_112a_rate_pct / 100.0
    ltcg_other_tax = buckets.ltcg_other_12_5 * rates.ltcg_other_rate_pct / 100.0
    special_tax = stcg_111a_tax + ltcg_112a_tax + ltcg_other_tax

    total_income = (
        normal_income + buckets.stcg_111a + buckets.ltcg_112a + buckets.ltcg_other_12_5
    )

    if regime == "new":
        # 87A applies only to the non-special-rate slice of income/tax, with
        # marginal relief above the threshold (Finance Act 2025).
        rebate = _rebate_87a(normal_income, normal_tax, config)
    else:
        # Old regime: the rebate is available only when *total* income is within the
        # (lower) threshold, but then it offsets the whole liability — including tax
        # on 111A/112A gain — and has no marginal relief.
        rebate = compute_rebate_87a(total_income, normal_tax + special_tax, config)

    # Split the post-rebate tax back across the two rate classes for reporting; the
    # old-regime rebate can spill out of the normal slice into the special one.
    normal_after_rebate = max(0.0, normal_tax - rebate)
    special_after_rebate = (normal_tax + special_tax - rebate) - normal_after_rebate

    rate, cap = _surcharge_rate_and_cap(total_income, config)
    surcharge = (
        normal_after_rebate * rate / 100.0
        + special_after_rebate * min(rate, cap) / 100.0
    )

    tax_before_cess = normal_after_rebate + special_after_rebate + surcharge
    cess = tax_before_cess * config.cess_pct / 100.0
    gross_tax = tax_before_cess + cess

    # Foreign tax credit (s.90/90A/91): relief against the whole liability, and it
    # can never exceed it.
    ftc = min(max(0.0, ftc_inr), gross_tax)

    return ItrTaxComputation(
        normal_income=normal_income,
        ltcg_112a_taxable=ltcg_112a_taxable,
        normal_tax_inr=normal_tax,
        stcg_111a_tax_inr=stcg_111a_tax,
        ltcg_112a_tax_inr=ltcg_112a_tax,
        ltcg_other_tax_inr=ltcg_other_tax,
        rebate_87a_inr=rebate,
        surcharge_inr=surcharge,
        cess_inr=cess,
        ftc_inr=ftc,
        total_tax_inr=gross_tax - ftc,
        chapter_via_inr=deductions,
        regime=regime,
    )


def compare_regimes(
    buckets: IncomeBuckets,
    fy_label: str,
    *,
    config_dir: Path = DEFAULT_CONFIG_DIR,
    chapter_via_inr: float = 0.0,
    ftc_inr: float = 0.0,
) -> dict:
    """Both regimes' liability for the same facts, and which is cheaper.

    Chapter VI-A deductions are passed to *both* computations and only land in the
    old-regime one, so the comparison reflects the real trade-off (the old regime's
    higher slabs versus its deductions). ``ftc_inr`` is the foreign tax credit
    already worked out for the return; it is offered to both regimes and each caps
    it at its own liability, so the chosen regime's side ties to the filed figure.
    """
    new = compute_return_tax(
        buckets, fy_label, regime="new", config_dir=config_dir,
        chapter_via_inr=chapter_via_inr, ftc_inr=ftc_inr,
    )
    old = compute_return_tax(
        buckets, fy_label, regime="old", config_dir=config_dir,
        chapter_via_inr=chapter_via_inr, ftc_inr=ftc_inr,
    )
    better = "old" if old.total_tax_inr < new.total_tax_inr else "new"
    return {
        "new": asdict(new),
        "old": asdict(old),
        "better": better,
        "saving_inr": abs(new.total_tax_inr - old.total_tax_inr),
    }
