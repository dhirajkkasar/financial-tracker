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
    # Special-rate income actually taxed, after any unused basic exemption.
    stcg_111a_taxable: float = 0.0
    ltcg_112a_taxable: float = 0.0   # also after the Rs 1.25L exemption
    ltcg_other_taxable: float = 0.0
    normal_tax_inr: float = 0.0
    stcg_111a_tax_inr: float = 0.0
    ltcg_112a_tax_inr: float = 0.0
    ltcg_other_tax_inr: float = 0.0
    rebate_87a_inr: float = 0.0
    surcharge_inr: float = 0.0     # after marginal relief
    surcharge_before_relief_inr: float = 0.0
    cess_inr: float = 0.0
    ftc_inr: float = 0.0           # foreign tax credit allowed (s.90/90A/91)
    total_tax_inr: float = 0.0     # net of the foreign tax credit
    chapter_via_inr: float = 0.0   # Chapter VI-A deduction allowed in this regime
    regime: str = "new"            # "new" (s.115BAC) or "old"
    total_income: float = 0.0      # rounded to Rs 10 (s.288A)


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


def chapter_via_declared(salary: list) -> dict[str, float]:
    """Sum the Chapter VI-A claims declared across Form 16s."""
    declared: dict[str, float] = {}
    for f in salary or []:
        for key, amount in (getattr(f, "chapter_via", None) or {}).items():
            declared[key] = declared.get(key, 0.0) + float(amount or 0.0)
    return declared


def allowed_chapter_via(
    declared: dict[str, float], fy_label: str, regime: str,
    config_dir: Path = DEFAULT_CONFIG_DIR,
) -> dict[str, float]:
    """The declared Chapter VI-A sections a regime allows.

    The old regime allows all of them; s.115BAC keeps only a short list.
    """
    if regime == "old":
        return dict(declared)
    path = config_dir / f"{fy_label}.yaml"
    raw = yaml.safe_load(path.read_text()) if path.exists() else {}
    keep = ((raw or {}).get("income_tax") or {}).get("new_regime_chapter_via") or []
    return {k: v for k, v in declared.items() if k in keep}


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


def _basic_exemption(config: IncomeTaxConfig) -> float:
    first = config.slabs[0] if config.slabs else None
    return float(first.up_to_inr or 0.0) if first and first.rate_pct == 0 else 0.0


def round_to_ten(amount: float) -> float:
    """Nearest multiple of ten rupees, paise ignored (s.288A / s.288B)."""
    return float((int(amount) + 5) // 10 * 10)


def _surcharge_with_relief(
    normal_income: float, normal_tax: float, special_income: float,
    special_tax: float, config: IncomeTaxConfig,
) -> tuple[float, float]:
    """(before, after) marginal relief.

    Crossing a surcharge threshold may not cost more than the income above it, so
    tax + surcharge is limited to what is due at the threshold plus that excess.
    """
    from app.engine.income_tax import compute_slab_tax

    total = normal_income + special_income
    rate, cap = _surcharge_rate_and_cap(total, config)
    before = normal_tax * rate / 100.0 + special_tax * min(rate, cap) / 100.0
    if not before:
        return 0.0, 0.0
    threshold = max(b.income_above_inr for b in config.surcharge_bands if total > b.income_above_inr)
    excess = total - threshold
    # The slice above the threshold comes out of slab income first.
    normal_at = max(0.0, normal_income - excess)
    special_at = special_tax
    if excess > normal_income:
        special_at *= (special_income - (excess - normal_income)) / special_income
    normal_tax_at, _ = compute_slab_tax(normal_at, config)
    rate_at, cap_at = _surcharge_rate_and_cap(threshold, config)
    due_at_threshold = (
        normal_tax_at * (1 + rate_at / 100.0)
        + special_at * (1 + min(rate_at, cap_at) / 100.0)
    )
    limit = due_at_threshold + excess - normal_tax - special_tax
    return before, max(0.0, min(before, limit))


def _rebate_87a(total_income: float, eligible_tax: float, config: IncomeTaxConfig) -> float:
    """New-regime 87A rebate including marginal relief (Finance Act 2025).

    Eligibility looks at *total* income, special-rate gains included; only the
    slab-rate tax (``eligible_tax``) can be rebated.
    """
    if config.rebate_87a is None:
        return 0.0
    threshold = config.rebate_87a.income_threshold_inr
    maximum = config.rebate_87a.max_rebate_inr
    if total_income <= threshold:
        return min(eligible_tax, maximum)
    # Marginal relief: tax cannot exceed the amount by which income exceeds the
    # threshold, so the rebate claws back only the excess.
    excess = total_income - threshold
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
    resident: bool = True,
    individual: bool = True,
) -> ItrTaxComputation:
    """Whole-return tax for a financial year under the new or old regime.

    ``chapter_via_inr`` is the Chapter VI-A deduction this regime allows (see
    ``allowed_chapter_via``); it can never exceed the income it is deducted from.
    """
    if regime not in ("new", "old"):
        raise ValueError(f"Unknown tax regime {regime!r} — expected 'new' or 'old'")

    config = load_income_tax_config(fy_label, config_dir, regime=regime)
    rates = load_itr_rates(fy_label, config_dir)

    gross_normal = (
        buckets.salary + buckets.other_interest + buckets.dividends
        + buckets.foreign_dividends + buckets.stcg_slab
    )
    deductions = min(max(0.0, chapter_via_inr), gross_normal)
    special_income = buckets.stcg_111a + buckets.ltcg_112a + buckets.ltcg_other_12_5
    # s.288A rounds *total* income; the adjustment falls on the slab-rate slice.
    unrounded = gross_normal - deductions
    total_income = round_to_ten(unrounded + special_income)
    normal_income = (
        max(0.0, total_income - special_income) if unrounded > 0 else 0.0
    )

    # A resident's unused basic exemption reduces special-rate gains (provisos to
    # s.111A(1), 112(1) and 112A(2)). Highest rate first, which costs least.
    spare = max(0.0, _basic_exemption(config) - normal_income) if resident else 0.0

    def _after_spare(gain: float) -> float:
        nonlocal spare
        used = min(spare, gain)
        spare -= used
        return gain - used

    stcg_111a_taxable = _after_spare(buckets.stcg_111a)
    ltcg_other_taxable = _after_spare(buckets.ltcg_other_12_5)
    ltcg_112a_taxable = _after_spare(
        max(0.0, buckets.ltcg_112a - rates.ltcg_112a_exemption_inr)
    )

    # Slab tax on normal income (special-rate gains are excluded from slabs).
    from app.engine.income_tax import compute_slab_tax

    normal_tax, _ = compute_slab_tax(normal_income, config)

    stcg_111a_tax = stcg_111a_taxable * rates.stcg_111a_rate_pct / 100.0
    ltcg_112a_tax = ltcg_112a_taxable * rates.ltcg_112a_rate_pct / 100.0
    ltcg_other_tax = ltcg_other_taxable * rates.ltcg_other_rate_pct / 100.0
    special_tax = stcg_111a_tax + ltcg_112a_tax + ltcg_other_tax

    if not (resident and individual):
        rebate = 0.0     # s.87A is for resident individuals; an HUF gets none
    elif regime == "new":
        rebate = _rebate_87a(total_income, normal_tax, config)
    else:
        # Old regime: the rebate is available only when *total* income is within the
        # (lower) threshold, but then it offsets the whole liability — including tax
        # on 111A/112A gain — and has no marginal relief.
        rebate = compute_rebate_87a(total_income, normal_tax + special_tax, config)

    # Split the post-rebate tax back across the two rate classes for reporting; the
    # old-regime rebate can spill out of the normal slice into the special one.
    normal_after_rebate = max(0.0, normal_tax - rebate)
    special_after_rebate = (normal_tax + special_tax - rebate) - normal_after_rebate

    surcharge_before, surcharge = _surcharge_with_relief(
        normal_income, normal_after_rebate, special_income, special_after_rebate, config
    )

    tax_before_cess = normal_after_rebate + special_after_rebate + surcharge
    cess = tax_before_cess * config.cess_pct / 100.0
    gross_tax = tax_before_cess + cess

    # Foreign tax credit (s.90/90A/91): relief against the whole liability, and it
    # can never exceed it.
    ftc = min(max(0.0, ftc_inr), gross_tax)

    return ItrTaxComputation(
        normal_income=normal_income,
        stcg_111a_taxable=stcg_111a_taxable,
        ltcg_112a_taxable=ltcg_112a_taxable,
        ltcg_other_taxable=ltcg_other_taxable,
        normal_tax_inr=normal_tax,
        stcg_111a_tax_inr=stcg_111a_tax,
        ltcg_112a_tax_inr=ltcg_112a_tax,
        ltcg_other_tax_inr=ltcg_other_tax,
        rebate_87a_inr=rebate,
        surcharge_inr=surcharge,
        surcharge_before_relief_inr=surcharge_before,
        cess_inr=cess,
        ftc_inr=ftc,
        total_tax_inr=gross_tax - ftc,
        chapter_via_inr=deductions,
        regime=regime,
        total_income=total_income,
    )


def compare_regimes(
    buckets: IncomeBuckets,
    fy_label: str,
    *,
    config_dir: Path = DEFAULT_CONFIG_DIR,
    chapter_via: dict[str, float] | None = None,
    ftc_inr: float = 0.0,
    resident: bool = True,
    individual: bool = True,
) -> dict:
    """Both regimes' liability for the same facts, and which is cheaper.

    ``chapter_via`` is the claim by section; each regime deducts what it allows, so
    the comparison reflects the real trade-off (higher slabs versus deductions). ``ftc_inr`` is the foreign tax credit
    already worked out for the return; it is offered to both regimes and each caps
    it at its own liability, so the chosen regime's side ties to the filed figure.
    """
    def _tax(regime: str) -> ItrTaxComputation:
        allowed = allowed_chapter_via(chapter_via or {}, fy_label, regime, config_dir)
        return compute_return_tax(
            buckets, fy_label, regime=regime, config_dir=config_dir,
            chapter_via_inr=sum(allowed.values()), ftc_inr=ftc_inr, resident=resident,
            individual=individual,
        )

    new, old = _tax("new"), _tax("old")
    better = "old" if old.total_tax_inr < new.total_tax_inr else "new"
    return {
        "new": asdict(new),
        "old": asdict(old),
        "better": better,
        "saving_inr": abs(new.total_tax_inr - old.total_tax_inr),
    }
