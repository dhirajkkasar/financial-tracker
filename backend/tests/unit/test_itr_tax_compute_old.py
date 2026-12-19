"""Old-regime tax computation and the new-vs-old comparison.

Expected values are hand-derived from the old-regime slabs in
``app/config/tax_rates/{FY}.yaml`` (0-2.5L nil, 2.5-5L 5%, 5-10L 20%, >10L 30%),
the old 87A rebate (total income <= Rs 5L, max Rs 12,500, no marginal relief) and
4% cess.
"""
from pathlib import Path

import pytest

from app.engine.income_tax import load_income_tax_config
from app.engine.itr.deductions import limit_claims
from app.engine.itr.tax_compute import IncomeBuckets, compare_regimes, compute_return_tax

CFG = Path("app/config/tax_rates")


# ── Config ────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("fy", ["2024-25", "2025-26", "2026-27"])
def test_every_fy_has_an_old_regime_block(fy):
    cfg = load_income_tax_config(fy, CFG, regime="old")
    assert [(s.up_to_inr, s.rate_pct) for s in cfg.slabs] == [
        (250_000, 0), (500_000, 5), (1_000_000, 20), (None, 30),
    ]
    assert cfg.rebate_87a.income_threshold_inr == 500_000
    assert cfg.rebate_87a.max_rebate_inr == 12_500
    assert cfg.cess_pct == 4


def test_a_missing_old_regime_block_is_refused(tmp_path):
    (tmp_path / "2099-00.yaml").write_text("income_tax:\n  slabs: []\n")
    with pytest.raises(ValueError, match="old-regime"):
        load_income_tax_config("2099-00", tmp_path, regime="old")


def test_an_unknown_regime_is_refused():
    with pytest.raises(ValueError, match="Unknown tax regime"):
        compute_return_tax(IncomeBuckets(salary=1_000_000), "2025-26", regime="flat")


# ── Slabs ─────────────────────────────────────────────────────────────────────

def test_old_slabs_charge_30pct_above_ten_lakh():
    # 2.5L nil + 2.5L@5% (12,500) + 5L@20% (100,000) + 5L@30% (150,000) = 262,500
    # + 4% cess = 273,000. Total income is above Rs 5L, so no 87A rebate.
    tax = compute_return_tax(IncomeBuckets(salary=1_500_000), "2025-26", regime="old")
    assert tax.normal_tax_inr == 262_500
    assert tax.rebate_87a_inr == 0.0
    assert tax.cess_inr == 10_500
    assert tax.total_tax_inr == 273_000
    assert tax.regime == "old"


def test_old_regime_is_dearer_than_new_at_the_same_income():
    old = compute_return_tax(IncomeBuckets(salary=1_500_000), "2025-26", regime="old")
    new = compute_return_tax(IncomeBuckets(salary=1_500_000), "2025-26")
    assert new.total_tax_inr == 109_200     # 105,000 + 4% cess
    assert old.total_tax_inr > new.total_tax_inr


def test_old_rebate_offsets_tax_on_special_rate_gains():
    # Rs 4L of 111A gain, nothing else: the unused 2.5L exemption leaves 1.5L taxed
    # at 20% = 30,000. The OLD rebate applies to all of it: 17,500 + 4% cess.
    old = compute_return_tax(IncomeBuckets(stcg_111a=400_000), "2025-26", regime="old")
    assert old.rebate_87a_inr == 12_500
    assert old.total_tax_inr == 18_200

    # The NEW rebate only touches slab tax, of which there is none.
    new = compute_return_tax(IncomeBuckets(stcg_111a=500_000), "2025-26")
    assert new.rebate_87a_inr == 0.0
    assert new.total_tax_inr == 20_800      # (5L - 4L exemption) @ 20% + cess


def test_old_rebate_stops_above_five_lakh_total_income():
    # Rs 5,10,000: just over the old threshold → no rebate at all (no marginal relief).
    tax = compute_return_tax(IncomeBuckets(salary=510_000), "2025-26", regime="old")
    assert tax.rebate_87a_inr == 0.0
    # 2.5L nil + 2.5L@5% (12,500) + 10,000@20% (2,000) = 14,500 + 4% cess.
    assert tax.total_tax_inr == 15_080


# ── Chapter VI-A ──────────────────────────────────────────────────────────────

def test_chapter_via_reduces_old_regime_income():
    # 10,00,000 - 1,50,000 = 8,50,000: 2.5L nil + 2.5L@5% (12,500) + 3.5L@20%.
    tax = compute_return_tax(
        IncomeBuckets(salary=1_000_000), "2025-26", regime="old", chapter_via_inr=150_000
    )
    assert tax.chapter_via_inr == 150_000
    assert tax.normal_income == 850_000
    assert tax.normal_tax_inr == 82_500
    assert tax.total_tax_inr == 85_800


def test_the_new_regime_allows_only_the_surviving_sections():
    claim = {"Section80C": 150_000.0, "Section80CCDEmployer": 60_000.0, "AnyOthSec80CCH": 5_000.0}
    assert limit_claims(claim, "2025-26", "new") == {
        "Section80CCDEmployer": 60_000.0, "AnyOthSec80CCH": 5_000.0}
    assert limit_claims(claim, "2025-26", "old") == claim


def test_deductions_cannot_exceed_the_income_they_come_out_of():
    tax = compute_return_tax(
        IncomeBuckets(salary=100_000), "2025-26", regime="old", chapter_via_inr=500_000
    )
    assert tax.chapter_via_inr == 100_000
    assert tax.normal_income == 0.0
    assert tax.total_tax_inr == 0.0


# ── Comparison ────────────────────────────────────────────────────────────────

def test_comparison_picks_the_cheaper_regime_and_its_saving():
    result = compare_regimes(IncomeBuckets(salary=1_500_000), "2025-26")
    assert set(result) == {"new", "old", "better", "saving_inr"}
    assert result["new"]["total_tax_inr"] == 109_200
    assert result["old"]["total_tax_inr"] == 273_000
    assert result["better"] == "new"
    assert result["saving_inr"] == 163_800


def test_comparison_can_favour_the_old_regime():
    # 5L of salary income is free in both; a big 80C claim only helps the old one.
    result = compare_regimes(
        IncomeBuckets(salary=400_000, stcg_111a=100_000), "2025-26",
        chapter_via={"old": 150_000.0},
    )
    assert result["old"]["total_tax_inr"] < result["new"]["total_tax_inr"]
    assert result["better"] == "old"


def test_comparison_applies_80c_only_to_the_old_regime():
    result = compare_regimes(
        IncomeBuckets(salary=1_000_000), "2025-26", chapter_via={"old": 150_000.0}
    )
    assert result["old"]["normal_income"] == 850_000
    assert result["new"]["normal_income"] == 1_000_000
