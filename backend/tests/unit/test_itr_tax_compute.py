"""Hand-derived new-regime tax computation for FY 2025-26.

Every expected value is computed by hand from the FY slabs in
``app/config/tax_rates/2025-26.yaml`` and the section 87A / 111A / 112A rules.
"""
from pathlib import Path

import pytest

from app.engine.income_tax import load_income_tax_config
from app.engine.itr.tax_compute import IncomeBuckets, compute_return_tax, load_itr_rates

CFG = Path("app/config/tax_rates")


# ── Config pins (the values these computations depend on) ─────────────────────

def test_fy2025_26_new_regime_rebate_is_12L_60k():
    # Finance Act 2025: 87A threshold raised to Rs 12L, max rebate Rs 60,000.
    cfg = load_income_tax_config("2025-26", CFG)
    assert cfg.rebate_87a.income_threshold_inr == 1_200_000
    assert cfg.rebate_87a.max_rebate_inr == 60_000


def test_fy2024_25_new_regime_rebate_is_7L_25k():
    # New-regime rebate for FY 2024-25 was Rs 7L / Rs 25,000 (not the old-regime
    # Rs 5L / Rs 12,500).
    cfg = load_income_tax_config("2024-25", CFG)
    assert cfg.rebate_87a.income_threshold_inr == 700_000
    assert cfg.rebate_87a.max_rebate_inr == 25_000


def test_itr_rates_defaults_cover_112a_exemption():
    rates = load_itr_rates("2025-26", CFG)
    assert rates.stcg_111a_rate_pct == 20.0
    assert rates.ltcg_112a_rate_pct == 12.5
    assert rates.ltcg_112a_exemption_inr == 125_000


# ── Slab + rebate ─────────────────────────────────────────────────────────────

def test_salary_at_the_rebate_ceiling_pays_nothing():
    # Rs 12L normal income → slab tax 20k (4-8L) + 40k (8-12L) = 60k; rebate 60k.
    tax = compute_return_tax(IncomeBuckets(salary=1_200_000), fy_label="2025-26")
    assert tax.normal_tax_inr == 60_000
    assert tax.rebate_87a_inr == 60_000
    assert tax.total_tax_inr == 0.0


def test_salary_above_rebate_pays_slab_tax_plus_cess():
    # Rs 16L: 20k + 40k + 60k (12-16L @15%) = 120k; no rebate; +4% cess.
    tax = compute_return_tax(IncomeBuckets(salary=1_600_000), fy_label="2025-26")
    assert tax.rebate_87a_inr == 0.0
    assert tax.total_tax_inr == 124_800


def test_87a_marginal_relief_just_above_threshold():
    # Rs 12.5L: slab tax 67.5k; marginal relief caps tax at 50k (income - 12L),
    # so the clawed-back rebate is 17.5k; +4% cess on 50k = 2k.
    tax = compute_return_tax(IncomeBuckets(salary=1_250_000), fy_label="2025-26")
    assert tax.rebate_87a_inr == 17_500
    assert tax.total_tax_inr == 52_000


def test_stcg_at_slab_counts_as_normal_income():
    tax = compute_return_tax(IncomeBuckets(stcg_slab=500_000), fy_label="2025-26")
    assert tax.normal_income == 500_000
    assert tax.rebate_87a_inr == 5_000  # wipes the 5% slab tax
    assert tax.total_tax_inr == 0.0


# ── Special rates ─────────────────────────────────────────────────────────────

def test_112a_exemption_and_rate():
    # Salary of 4L uses up the basic exemption and is itself untaxed.
    tax = compute_return_tax(IncomeBuckets(salary=400_000, ltcg_112a=300_000), fy_label="2025-26")
    assert tax.ltcg_112a_taxable == 175_000
    assert tax.ltcg_112a_tax_inr == 21_875
    assert tax.total_tax_inr == 22_750  # +4% cess


def test_87a_does_not_offset_112a_tax():
    tax = compute_return_tax(
        IncomeBuckets(salary=400_000, ltcg_112a=300_000), fy_label="2025-26"
    )
    assert tax.rebate_87a_inr == 0.0
    assert tax.total_tax_inr == 22_750


def test_rebate_offsets_only_normal_income_not_special_rates():
    # Total income 10L is within 12L: the slab tax is rebated, the 112A tax survives.
    tax = compute_return_tax(
        IncomeBuckets(salary=700_000, ltcg_112a=300_000), fy_label="2025-26"
    )
    assert tax.rebate_87a_inr == 15_000
    assert tax.ltcg_112a_tax_inr == 21_875
    assert tax.total_tax_inr == 22_750


def test_stcg_111a_rate():
    tax = compute_return_tax(IncomeBuckets(salary=400_000, stcg_111a=100_000), fy_label="2025-26")
    assert tax.stcg_111a_tax_inr == 20_000
    assert tax.total_tax_inr == 20_800


# ── Surcharge ─────────────────────────────────────────────────────────────────

def test_surcharge_10pct_on_normal_income_above_50L():
    # Rs 60L normal: slab tax 13.8L; 10% surcharge (not capped for slab income).
    tax = compute_return_tax(IncomeBuckets(other_interest=6_000_000), fy_label="2025-26")
    assert tax.normal_tax_inr == 1_380_000
    assert tax.rebate_87a_inr == 0.0
    assert tax.surcharge_inr == 138_000
    assert tax.total_tax_inr == 1_578_720  # +4% cess on 15.18L


def test_surcharge_on_capital_gains_capped_at_15pct():
    # Rs 2.5Cr of 12.5% LTCG: band rate is 25% but gains are capped at 15%.
    tax = compute_return_tax(IncomeBuckets(salary=400_000, ltcg_other_12_5=25_000_000), fy_label="2025-26")
    assert tax.ltcg_other_tax_inr == 3_125_000
    assert tax.surcharge_inr == 468_750  # 15% of 31.25L
    assert tax.total_tax_inr == 3_737_500


# ── Foreign income + tax credit ───────────────────────────────────────────────

def test_foreign_dividends_are_slab_income():
    tax = compute_return_tax(
        IncomeBuckets(foreign_dividends=500_000), fy_label="2025-26"
    )
    assert tax.normal_income == 500_000
    assert tax.rebate_87a_inr == 5_000     # <= Rs 12L → fully rebated
    assert tax.total_tax_inr == 0.0


def test_foreign_tax_credit_reduces_the_liability():
    # Rs 16L normal: 120k tax + 4% cess = 124,800. A 24,800 credit → 100,000.
    tax = compute_return_tax(
        IncomeBuckets(other_interest=1_600_000), fy_label="2025-26", ftc_inr=24_800
    )
    assert tax.ftc_inr == 24_800
    assert tax.total_tax_inr == 100_000


def test_foreign_tax_credit_cannot_exceed_the_liability():
    tax = compute_return_tax(
        IncomeBuckets(other_interest=1_600_000), fy_label="2025-26", ftc_inr=999_999_999
    )
    assert tax.ftc_inr == 124_800
    assert tax.total_tax_inr == 0.0


def test_no_foreign_tax_credit_leaves_the_liability_untouched():
    tax = compute_return_tax(
        IncomeBuckets(other_interest=1_600_000), fy_label="2025-26", ftc_inr=0.0
    )
    assert tax.ftc_inr == 0.0
    assert tax.total_tax_inr == 124_800


# ── Guard rails ───────────────────────────────────────────────────────────────

def test_an_unknown_regime_is_refused():
    # A typo must not silently fall back to one of the two real regimes.
    with pytest.raises(ValueError):
        compute_return_tax(IncomeBuckets(salary=1_000_000), fy_label="2025-26", regime="old-ish")


def test_surcharge_on_dividends_is_capped_at_15_percent():
    """Above Rs 2 crore salary bears 25%, the dividends' share of the slab tax 15%."""
    tax = compute_return_tax(IncomeBuckets(salary=20_000_000, dividends=10_000_000), fy_label="2025-26")
    share = tax.normal_tax_inr / 3
    assert tax.surcharge_inr == pytest.approx(2 * share * .25 + share * .15)
    same_without = compute_return_tax(IncomeBuckets(salary=30_000_000), fy_label="2025-26")
    assert same_without.surcharge_inr == pytest.approx(tax.normal_tax_inr * .25)


def test_a_years_rates_are_read_from_the_file_once(tmp_path, monkeypatch):
    """Harvesting works the year's tax out for every lot; reading the file each time made up most of its time."""
    import app.engine.itr.tax_compute as module
    (tmp_path / "2025-26.yaml").write_text("income_tax: {itr_rates: {stcg_111a_rate_pct: 21}}")
    read, load = [], module.yaml.safe_load
    monkeypatch.setattr(module.yaml, "safe_load", lambda text: read.append(1) or load(text))
    assert [load_itr_rates("2025-26", tmp_path).stcg_111a_rate_pct for _ in range(3)] == [21.0] * 3
    assert len(read) == 1
