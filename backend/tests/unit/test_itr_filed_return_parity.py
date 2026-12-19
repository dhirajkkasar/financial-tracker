"""Behaviours confirmed against a real, accepted ITR-2 (all figures here are synthetic)."""
import json

import pytest

from app.engine.itr.builders import get_builder
from app.engine.itr.schema_validation import validate_itr_json
from app.engine.itr.tax_compute import IncomeBuckets, compute_return_tax
from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import assemble_draft


def _asset(gain, sale=None, *, slab=False, exempt=False, kind="MF", lots=()):
    a = {"asset_name": "X", "asset_type": kind, "gain": gain, "is_slab": slab,
         "ltcg_exempt_eligible": exempt, "ltcg_lots": list(lots)}
    if sale is not None:
        a.update(sale_value=sale, cost=sale - gain)
    return a


def _lot(units, buy, sell):
    return {"buy_date": "2022-01-01", "sell_date": "2025-06-01", "units": units,
            "buy_price_per_unit": buy, "sell_price_per_unit": sell, "jan31_2018_price": None}


def _run(stcg=(), ltcg=(), cf=None, **form16):
    f = {"gross_salary": 10_000_000.0, "standard_deduction": 75_000.0, **form16}
    inp = ReturnInput(
        member_id=1, fy_label="2025-26", ay_label="2026-27", pan="ABCPE1234F", name="T",
        salary=[Form16SummaryIn(employer_tan="BLRA00000Z", **f)],
    )
    d = assemble_draft(inp, {
        "stcg": {"assets": list(stcg)}, "ltcg": {"assets": list(ltcg)},
        "carryforward_opening": cf or {},
    })
    doc = get_builder("ITR-2", "2026-27").build(d, inp)
    return d, doc, doc["ITR"]["ITR2"]


def _cf(stcl=0.0, ltcl=0.0):
    row = lambda x: [{"fy_label": "2022-23", "remaining_inr": x, "expires_fy_label": "2030-31",
                      "date_of_filing": "2023-07-01"}] if x else []
    return {"stcl": row(stcl), "ltcl": row(ltcl)}


# ── salary ────────────────────────────────────────────────────────────────────

def test_gross_salary_is_salary_plus_perquisites():
    _, _, b = _run(perquisites=4_000_000.0)
    s = b["ScheduleS"]["Salaries"][0]["Salarys"]
    assert (s["Salary"], s["ValueOfPerquisites"], s["GrossSalary"]) == (
        6_000_000, 4_000_000, 10_000_000)


# ── losses ────────────────────────────────────────────────────────────────────

def test_a_same_year_loss_reduces_total_income_once():
    _, doc, b = _run(stcg=[_asset(500_000.0, 900_000.0), _asset(-300_000.0, 100_000.0)])
    assert b["PartB-TI"]["TotalIncome"] == 9_925_000 + 200_000
    assert b["PartB-TI"]["CurrentYearLoss"] == 0     # that cell is for house-property/OS losses
    assert validate_itr_json(doc, "2026-27").ok


def test_stcl_against_ltcg_is_reported_in_its_own_cells():
    _, doc, b = _run(
        stcg=[_asset(-12_000.0, 168_000.0)],
        ltcg=[_asset(31_000.0, 600_000.0, exempt=True, lots=[_lot(100, 5_690, 6_000)])],
        cf=_cf(stcl=1_000_000.0, ltcl=300_000.0),
    )
    cg = b["ScheduleCGFor23"]
    assert cg["ShortTermCapGainFor23"]["TotalSTCG"] == -12_000
    assert cg["SumOfCGIncm"] == 19_000
    cur = cg["CurrYrLosses"]
    assert cur["InLossSetOff"]["StclSetoff20Per"] == 12_000
    assert cur["InLossSetOff"]["LtclSetOff12_5Per"] == 0
    assert cur["TotLossSetOff"]["StclSetoff20Per"] == 12_000
    assert cur["InLtcg12_5Per"] | {"CurrYearIncome": 31_000, "StclSetoff20Per": 12_000,
                                   "CurrYrCapGain": 19_000} == cur["InLtcg12_5Per"]
    # Brought-forward LTCL (usable only here) goes before the more flexible STCL.
    left = b["ScheduleCFL"]["TotalLossCFSummary"]["LossSummaryDetail"]
    assert left["TotalLTCGPTILossCF"] == 300_000 - 19_000
    assert left["TotalSTCGPTILossCF"] == 1_000_000
    assert b["PartB-TI"]["CapGain"]["TotalCapGains"] == 19_000
    assert b["PartB-TI"]["BroughtFwdLossesSetoff"] == 19_000
    assert b["PartB-TI"]["IncChargeableTaxSplRates"] == 0
    assert "ScheduleSI" not in b
    assert validate_itr_json(doc, "2026-27").ok


def test_cyla_and_bfla_carry_every_head():
    _, _, b = _run(stcg=[_asset(50_000.0, 80_000.0)])
    for head, amount in (("Salary", 9_925_000), ("STCG20Per", 50_000)):
        assert b["ScheduleCYLA"][head]["IncCYLA"]["IncOfCurYrAfterSetOff"] == amount
        assert b["ScheduleBFLA"][head]["IncBFLA"]["IncOfCurYrAfterSetOffBFLosses"] == amount


def test_slab_rated_long_term_gain_is_not_taxed_at_12_5_percent():
    d, _, _ = _run(ltcg=[_asset(40_000.0, 90_000.0, slab=True)])
    assert d.buckets["stcg_slab"] == 40_000
    assert d.buckets["ltcg_other_12_5"] == 0


# ── Schedule CG ───────────────────────────────────────────────────────────────

def test_schedule_cg_reports_the_real_consideration_and_cost():
    _, _, b = _run(stcg=[_asset(50_000.0, 800_000.0)],
                   ltcg=[_asset(20_000.0, 300_000.0)])
    st = b["ScheduleCGFor23"]["ShortTermCapGainFor23"]["EquityMFonSTT"][0]["EquityMFonSTTDtls"]
    assert (st["FullConsideration"], st["DeductSec48"]["TotalDedn"], st["BalanceCG"]) == (
        800_000, 750_000, 50_000)
    lt = b["ScheduleCGFor23"]["LongTermCapGain23"]["SaleofAssetNADtls"]["SaleofAssetNA"]
    assert (lt["FullConsideration"], lt["DeductSec48"]["AquisitCost"]) == (300_000, 280_000)


def test_foreign_shares_are_reported_as_unquoted_even_at_zero_gain():
    _, _, b = _run(stcg=[_asset(0.0, 700_000.0, slab=True, kind="STOCK_US")])
    row = b["ScheduleCGFor23"]["ShortTermCapGainFor23"]["SaleOnOtherAssets"]
    assert row["FullValueConsdRecvUnqshr"] == row["FullConsideration"] == 700_000
    assert row["DeductSec48"]["TotalDedn"] == 700_000


def test_four_decimal_units_pass_validation():
    _, doc, _ = _run(ltcg=[_asset(39_653.0, None, exempt=True, lots=[_lot(39653.026, 10, 11)])])
    assert "NumSharesUnits" not in validate_itr_json(doc, "2026-27").render()


# ── tax ───────────────────────────────────────────────────────────────────────

def test_total_income_is_rounded_to_ten_rupees():
    d, _, b = _run(gross_salary=10_075_004.0)
    assert b["PartB-TI"]["TotalIncome"] == 10_000_000
    assert d.tax["normal_tax_inr"] == 2_580_000


def test_gross_tax_liability_includes_cess_and_amt_cells_stay_zero():
    _, _, b = _run()
    tti = b["PartB_TTI"]
    c = tti["ComputationOfTaxLiability"]
    assert c["GrossTaxLiability"] == c["TaxPayableOnRebate"] + c["TotalSurcharge"] + c["EducationCess"]
    assert c["GrossTaxLiability"] == c["NetTaxLiability"] == c["GrossTaxPay"]["TaxInc17"]
    assert c["SurchargeOnAboveCrore"] == c["TotalSurcharge"] > 0
    assert tti["Surcharge"] == tti["HealthEduCess"] == tti["TotalTaxPayablDeemedTotInc"] == 0


@pytest.mark.parametrize("fy", ["2024-25", "2025-26", "2026-27"])
def test_new_regime_surcharge_stops_at_25_percent(fy):
    t = compute_return_tax(IncomeBuckets(salary=100_000_000), fy)
    assert t.surcharge_inr == pytest.approx(t.normal_tax_inr * 0.25)


def test_old_regime_surcharge_still_reaches_37_percent():
    t = compute_return_tax(IncomeBuckets(salary=100_000_000), "2025-26", regime="old")
    assert t.surcharge_inr == pytest.approx(t.normal_tax_inr * 0.37)


def test_surcharge_marginal_relief_just_above_50_lakh():
    # Tax at 50L is 10,80,000; at 50.1L it may rise by at most the extra 10,000.
    t = compute_return_tax(IncomeBuckets(salary=5_010_000), "2025-26")
    assert t.normal_tax_inr == 1_083_000
    assert t.surcharge_inr == 7_000
    assert t.surcharge_before_relief_inr == 108_300


def test_surcharge_marginal_relief_at_a_higher_band_counts_the_lower_bands_surcharge():
    # At 1 cr: tax 25,80,000 + 10% surcharge. Rs 10,000 more income cannot cost more.
    t = compute_return_tax(IncomeBuckets(salary=10_010_000), "2025-26")
    assert t.normal_tax_inr + t.surcharge_inr == 2_580_000 * 1.10 + 10_000


# ── s.87A ─────────────────────────────────────────────────────────────────────

def test_87a_threshold_counts_special_rate_gains():
    # Rs 11L of salary alone is rebated; with Rs 10L of LTCG total income is Rs 21L.
    t = compute_return_tax(IncomeBuckets(salary=1_100_000, ltcg_112a=1_000_000), "2025-26")
    assert t.rebate_87a_inr == 0


def test_87a_marginal_relief_measures_the_excess_of_total_income():
    # Total 12,10,000: tax on slab income may not exceed the Rs 10,000 excess.
    t = compute_return_tax(IncomeBuckets(salary=1_100_000, ltcg_112a=110_000), "2025-26")
    assert t.normal_tax_inr - t.rebate_87a_inr == 10_000


# ── Form 16 → return ──────────────────────────────────────────────────────────

def test_employer_nps_is_deducted_once_under_the_new_regime():
    d, doc, b = _run(
        gross_salary=2_500_000.0, total_taxable_income=2_325_000.0, tds=400_000.0,
        chapter_via={"Section80CCDEmployer": 100_000.0, "Section80C": 150_000.0},
    )
    assert b["PartB-TI"]["Salaries"] == 2_425_000      # not the figure already net of VI-A
    via = b["ScheduleVIA"]["DeductUndChapVIA"]
    assert (via["Section80CCDEmployer"], via.get("Section80C", 0)) == (100_000, 0)
    assert b["PartB-TI"]["DeductionsUnderScheduleVIA"] == 100_000
    assert b["PartB-TI"]["TotalIncome"] == 2_325_000
    assert d.regime_comparison["new"]["chapter_via_inr"] == 100_000
    assert d.regime_comparison["old"]["chapter_via_inr"] == 250_000


def test_salary_tds_is_listed_and_counted_as_paid():
    _, _, b = _run(tds=400_000.0, employer_name="Acme", profits_in_lieu=5_000.0)
    tds = b["ScheduleTDS1"]
    assert tds["TotalTDSonSalaries"] == tds["TDSonSalary"][0]["TotalTDSSal"] == 400_000
    assert tds["TDSonSalary"][0]["IncChrgSal"] == 9_925_000
    paid = b["PartB_TTI"]["TaxPaid"]["TaxesPaid"]
    assert paid["TDS"] == paid["TotalTaxesPaid"] == 400_000
    assert b["ScheduleS"]["Salaries"][0]["Salarys"]["ProfitsinLieuOfSalary"] == 5_000


# ── Unused basic exemption (provisos to s.111A, 112 and 112A) ─────────────────

def test_unused_basic_exemption_covers_special_rate_gains():
    t = compute_return_tax(IncomeBuckets(salary=100_000, stcg_111a=100_000), "2025-26")
    assert t.total_tax_inr == 0


def test_unused_basic_exemption_is_used_against_the_highest_rate_first():
    # 4L limit - 1L salary = 3L: all 2L of STCG, then 1L of the other LTCG.
    t = compute_return_tax(
        IncomeBuckets(salary=100_000, stcg_111a=200_000, ltcg_other_12_5=1_500_000), "2025-26")
    assert (t.stcg_111a_taxable, t.ltcg_other_taxable) == (0, 1_400_000)


def test_non_residents_get_no_such_adjustment():
    t = compute_return_tax(
        IncomeBuckets(salary=100_000, stcg_111a=100_000), "2025-26", resident=False)
    assert t.stcg_111a_tax_inr == 20_000
