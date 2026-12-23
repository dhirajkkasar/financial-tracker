"""ITR-2 AY 2026-27 builder — metadata, personal info, salary, other income."""
from datetime import date

import pytest
from jsonschema import Draft4Validator

from app.engine.itr.builders import UnsupportedFormError, get_builder
from app.engine.itr.schema_loader import load_itr_schema
from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import ReturnDraft


def _draft(**kw):
    base = dict(
        member_id=1, fy_label="2025-26", ay_label="2026-27", form="ITR2",
        form_reasons=[], salary_taxable=0.0,
        buckets={"other_interest": 10_000.0, "dividends": 5_000.0},
        gross={}, tax={},
        schedule_112a={}, setoff={}, carryforward={}, warnings=[],
    )
    base.update(kw)
    return ReturnDraft(**base)


def _input(**kw):
    base = dict(
        member_id=1, fy_label="2025-26", ay_label="2026-27",
        pan="ABCPE1234F", name="Test Taxpayer", dob="1990-01-01",
        address={
            "line1": "1 Example Road", "line2": "Example Area", "city": "Pune",
            "state_code": "27", "email": "taxpayer@example.com", "mobile": "9876543210",
        },
        salary=[Form16SummaryIn(
            employer_name="Acme Technologies", employer_tan="BLRA00000Z",
            employer_address="Acme Park, Pune", gross_salary=2_000_000.0,
            exemptions_10=50_000.0, standard_deduction=75_000.0,
            professional_tax=2_500.0,
        )],
        other_income={"savings_interest": 10_000.0, "dividends": 5_000.0},
        verification={"name": "Test Taxpayer", "father_name": "Test Father", "capacity": "S"},
    )
    base.update(kw)
    return ReturnInput(**base)


def _build(doc_input=None, draft=None, generated_on=None):
    builder = get_builder("ITR-2", "2026-27")
    return builder.build(draft or _draft(), doc_input or _input(), generated_on=generated_on)


def _assert_schema_valid(doc):
    schema = load_itr_schema("2026-27", "ITR-2")
    errors = sorted(Draft4Validator(schema).iter_errors(doc), key=lambda e: list(e.path))
    assert not errors, "\n".join(f"{'/'.join(map(str, e.path))}: {e.message}" for e in errors[:10])


# ── registry ──────────────────────────────────────────────────────────────────

def test_registry_resolves_itr2_ay2026():
    builder = get_builder("ITR-2", "2026-27")
    assert builder.form == "ITR-2"
    assert builder.ay_label == "2026-27"


def test_unknown_form_raises():
    with pytest.raises(UnsupportedFormError):
        get_builder("ITR-9", "2026-27")


# ── document shape ────────────────────────────────────────────────────────────

def test_document_is_schema_valid():
    doc = _build()
    assert set(doc.keys()) == {"ITR"}
    assert set(doc["ITR"].keys()) == {"ITR2"}
    _assert_schema_valid(doc)


def test_form_constants_are_the_literal_schema_values():
    f = _build()["ITR"]["ITR2"]["Form_ITR2"]
    assert f["FormName"] == "ITR-2"
    assert f["AssessmentYear"] == "2026"
    assert f["SchemaVer"] == "Ver1.0"
    assert f["FormVer"] == "Ver1.0"


def test_creation_info_is_pattern_valid_and_dated_after_ay_open():
    body = _build(generated_on=date(2026, 2, 1))["ITR"]["ITR2"]
    ci = body["CreationInfo"]
    assert ci["SWCreatedBy"] == "SW00000000"
    # A date before 2026-04-01 is clamped forward to the AY's opening date.
    assert ci["JSONCreationDate"] >= "2026-04-01"


def test_personal_info_carries_identity():
    pi = _build()["ITR"]["ITR2"]["PartA_GEN1"]["PersonalInfo"]
    assert pi["PAN"] == "ABCPE1234F"
    assert pi["AssesseeName"]["SurNameOrOrgName"] == "Test Taxpayer"
    assert pi["Address"]["StateCode"] == "27"
    assert pi["Address"]["EmailAddress"] == "taxpayer@example.com"


def test_filing_status_defaults_to_new_regime():
    fs = _build()["ITR"]["ITR2"]["PartA_GEN1"]["FilingStatus"]
    assert fs["OptOutNewTaxRegime"] == "N"
    assert fs["ResidentialStatus"] == "RES"


def test_verification_declaration_has_name_and_pan():
    decl = _build()["ITR"]["ITR2"]["Verification"]["Declaration"]
    assert decl["AssesseeVerName"] == "Test Taxpayer"
    assert decl["FatherName"] == "Test Father"
    assert decl["AssesseeVerPAN"] == "ABCPE1234F"


# ── Schedule S ────────────────────────────────────────────────────────────────

def test_schedule_s_is_itemised_not_totals_only():
    s = _build()["ITR"]["ITR2"]["ScheduleS"]
    assert len(s["Salaries"]) == 1
    row = s["Salaries"][0]
    assert row["NameOfEmployer"] == "Acme Technologies"
    assert row["Salarys"]["GrossSalary"] == 2_000_000
    assert s["TotalGrossSalary"] == 2_000_000
    assert s["AllwncExtentExemptUs10"] == 50_000
    assert s["NetSalary"] == 1_950_000
    assert s["DeductionUnderSection16ia"] == 75_000
    assert s["ProfessionalTaxUs16iii"] == 0
    assert s["TotIncUnderHeadSalaries"] == 1_875_000


def test_no_salary_omits_schedule_s_but_stays_valid():
    doc = _build(_input(salary=[]))
    assert "ScheduleS" not in doc["ITR"]["ITR2"]
    _assert_schema_valid(doc)


# ── Schedule OS ───────────────────────────────────────────────────────────────

def test_schedule_os_carries_interest_and_dividends():
    os_sched = _build()["ITR"]["ITR2"]["ScheduleOS"]
    other = os_sched["IncOthThanOwnRaceHorse"]
    assert other["IntrstFrmSavingBank"] == 10_000
    assert other["DividendGross"] == 5_000
    assert other["BalanceNoRaceHorse"] == 15_000
    assert os_sched["IncChargeable"] == 15_000


# ── capital gains, 112A, SI, Part B, CFL ──────────────────────────────────────

def _rich_draft(**overrides):
    from dataclasses import asdict

    from app.engine.itr.schedule_112a import Schedule112ALot, build_schedule_112a
    from app.engine.itr.tax_compute import IncomeBuckets, compute_return_tax

    lots = [Schedule112ALot(
        isin="INE002A01018", name="Reliance Industries", units=100.0,
        buy_date=date(2023, 1, 10), cost_per_unit=1500.0, sale_price_per_unit=2000.0,
    )]
    schedule = build_schedule_112a(lots)  # balance = 100 x (2000 - 1500) = 50,000
    buckets = IncomeBuckets(
        salary=1_872_500.0, other_interest=10_000.0, dividends=5_000.0,
        stcg_111a=100_000.0, ltcg_112a=float(schedule.balance),
    )
    tax = compute_return_tax(buckets, "2025-26")
    base = dict(
        salary_taxable=1_872_500.0,
        buckets=asdict(buckets),
        gross={
            "stcg_111a": 100_000.0, "stcg_slab": 0.0,
            "ltcg_112a": float(schedule.balance), "ltcg_other_12_5": 0.0,
            "stcg_loss": 0.0, "ltcg_loss": 0.0,
        },
        tax=asdict(tax),
        schedule_112a=asdict(schedule),
        setoff={"stcl_on_stcg": 0.0, "stcl_on_ltcg": 0.0, "ltcl_on_ltcg": 0.0,
                "cf_stcl_used": 0.0, "cf_ltcl_used": 0.0},
        carryforward={"brought_forward": [],
                      "created_this_year": {"stcl": 0.0, "ltcl": 0.0}},
    )
    base.update(overrides)
    return _draft(**base), tax


def test_schedule_cg_is_itemised_with_stcg_111a_and_ltcg_112a():
    draft, _ = _rich_draft()
    cg = _build(draft=draft)["ITR"]["ITR2"]["ScheduleCGFor23"]

    stcg_row = cg["ShortTermCapGainFor23"]["EquityMFonSTT"][0]
    assert stcg_row["MFSectionCode"] == "1A"
    assert stcg_row["EquityMFonSTTDtls"]["BalanceCG"] == 100_000
    assert cg["ShortTermCapGainFor23"]["TotalSTCG"] == 100_000

    lt = cg["LongTermCapGain23"]
    assert lt["SaleOfEquityShareUs112A"]["BalanceCG"] == 50_000
    assert lt["TotalLTCG"] == 50_000
    assert cg["SumOfCGIncm"] == 150_000
    assert cg["TotScheduleCGFor23"] == 150_000


def test_cg_b3a_ties_to_schedule_112a_col14_total():
    draft, _ = _rich_draft()
    body = _build(draft=draft)["ITR"]["ITR2"]
    b3a = body["ScheduleCGFor23"]["LongTermCapGain23"]["SaleOfEquityShareUs112A"]["BalanceCG"]
    assert b3a == body["Schedule112A"]["Balance112A"] == body["Schedule112A"]["TotalBalance112A"]


def test_schedule_112a_rows_and_totals_sum():
    draft, _ = _rich_draft()
    s = _build(draft=draft)["ITR"]["ITR2"]["Schedule112A"]
    assert len(s["Schedule112ADtls"]) == 1
    row = s["Schedule112ADtls"][0]
    assert row["ShareOnOrBefore"] == "AE"
    assert row["ISINCode"] == "INNOTREQUIRD"
    assert row["TotSaleValue"] == 200_000
    assert row["Balance"] == 50_000
    assert s["Balance112A"] == sum(r["Balance"] for r in s["Schedule112ADtls"])


def test_schedule_si_carries_special_rate_income():
    draft, _ = _rich_draft()
    si = _build(draft=draft)["ITR"]["ITR2"]["ScheduleSI"]
    by_code = {l["SecCode"]: l for l in si["SplCodeRateTax"]}
    assert by_code["1A"]["SplRateInc"] == 100_000
    assert by_code["1A"]["SplRateIncTax"] == 20_000
    assert si["TotSplRateInc"] == 100_000
    assert si["TotSplRateIncTax"] == 20_000


def test_part_b_ti_carries_gross_gains_and_ties_to_net():
    draft, _ = _rich_draft()
    ti = _build(draft=draft)["ITR"]["ITR2"]["PartB-TI"]
    assert ti["CapGain"]["TotalCapGains"] == 150_000          # gross, before set-off
    assert ti["CurrentYearLoss"] == 0
    assert ti["GrossTotalIncome"] == 1_872_500 + 15_000 + 150_000
    assert ti["TotalIncome"] == ti["GrossTotalIncome"]
    assert ti["IncChargeTaxSplRate111A112"] == 100_000        # 112A below the 1.25L exemption


def test_part_b_tti_recomputes_to_the_same_total_as_tax_compute():
    draft, tax = _rich_draft()
    tti = _build(draft=draft)["ITR"]["ITR2"]["PartB_TTI"]
    ctl = tti["ComputationOfTaxLiability"]
    assert ctl["NetTaxLiability"] == round(tax.total_tax_inr)
    assert ctl["TaxPayableOnTI"]["TaxPayableOnTotInc"] == round(tax.normal_tax_inr) + round(
        tax.stcg_111a_tax_inr + tax.ltcg_112a_tax_inr + tax.ltcg_other_tax_inr
    )
    assert tti["AssetOutIndiaFlag"] == "NO"


def test_part_b_ti_does_not_deduct_a_capital_loss_again():
    # Schedule CG already nets it; CurrentYearLoss is for house-property/OS losses.
    draft, _ = _rich_draft(
        setoff={"stcl_on_stcg": 30_000.0, "stcl_on_ltcg": 0.0, "ltcl_on_ltcg": 0.0,
                "cf_stcl_used": 0.0, "cf_ltcl_used": 0.0},
    )
    ti = _build(draft=draft)["ITR"]["ITR2"]["PartB-TI"]
    assert ti["CurrentYearLoss"] == 0
    assert ti["BalanceAfterSetoffLosses"] == ti["TotalTI"]
    assert ti["GrossTotalIncome"] == ti["BalanceAfterSetoffLosses"]


def test_schedule_cfl_reports_carried_forward_losses():
    draft, _ = _rich_draft(
        carryforward={
            "brought_forward": [{
                "loss_type": "STCL", "ay_label": "2025-26", "amount": 5_000.0,
                "remaining": 5_000.0, "filing_date": "2025-07-31",
            }],
            "created_this_year": {"stcl": 20_000.0, "ltcl": 7_000.0},
        },
    )
    cfl = _build(draft=draft)["ITR"]["ITR2"]["ScheduleCFL"]
    # Carried forward = opening pool (5,000) - set off (0) + created (20,000).
    assert cfl["TotalLossCFSummary"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 25_000
    assert cfl["TotalLossCFSummary"]["LossSummaryDetail"]["TotalLTCGPTILossCF"] == 7_000
    assert cfl["TotalOfBFLossesEarlierYrs"]["LossSummaryDetail"]["TotalSTCGPTILossCF"] == 5_000
    # The prior-year STCL is placed under its own block, with its filing date.
    blk = cfl["LossCFFromPrevYrToAY"]["CarryFwdLossDetail"]
    assert blk["TotalSTCGPTILossCF"] == 5_000
    assert blk["DateOfFiling"] == "2025-07-31"


def test_schedule_bfla_records_brought_forward_setoff():
    draft, _ = _rich_draft(
        cyl={"stcg_111a": 120_000.0, "stcg_slab": 0.0,
             "ltcg_112a": 50_000.0, "ltcg_other_12_5": 0.0},
        setoff={"stcl_on_stcg": 0.0, "stcl_on_ltcg": 0.0, "ltcl_on_ltcg": 0.0,
                "cf_stcl_used": 20_000.0, "cf_ltcl_used": 0.0},
    )
    bfla = _build(draft=draft)["ITR"]["ITR2"]["ScheduleBFLA"]
    stcg = bfla["STCG20Per"]["IncBFLA"]
    assert stcg["IncOfCurYrUndHeadFromCYLA"] == 120_000
    assert stcg["BFlossPrevYrUndSameHeadSetoff"] == 20_000
    assert stcg["IncOfCurYrAfterSetOffBFLosses"] == 100_000
    assert bfla["TotalBFLossSetOff"]["TotBFLossSetoff"] == 20_000


def test_full_cg_document_is_schema_valid():
    draft, _ = _rich_draft()
    _assert_schema_valid(_build(draft=draft))


# ── Schedule FA ───────────────────────────────────────────────────────────────

def test_foreign_assets_populate_schedule_fa_and_the_flag():
    draft, _ = _rich_draft(foreign_assets=[{
        "country": "UNITED STATES OF AMERICA", "entity": "Acme Inc",
        "address": "1 Example St", "zip_code": "19801",
        "acquire_date": "2023-05-10",
        "initial": 100_000.0, "peak": 150_000.0, "closing": 140_000.0,
        "gross_paid": 0.0, "gross_proceeds": 0.0,
    }])
    doc = _build(draft=draft)
    body = doc["ITR"]["ITR2"]
    row = body["ScheduleFA"]["DtlsForeignEquityDebtInterest"][0]
    assert row["CountryCodeExcludingIndia"] == "2"
    assert row["ClosingBalance"] == 140_000
    assert body["PartB_TTI"]["AssetOutIndiaFlag"] == "YES"
    _assert_schema_valid(doc)


def test_no_foreign_assets_omits_schedule_fa_and_clears_the_flag():
    doc = _build()
    body = doc["ITR"]["ITR2"]
    assert "ScheduleFA" not in body
    assert body["PartB_TTI"]["AssetOutIndiaFlag"] == "NO"
    _assert_schema_valid(doc)


# ── Schedule FSI / TR1 ────────────────────────────────────────────────────────

def test_foreign_income_populates_fsi_tr1_and_the_credit():
    from dataclasses import asdict

    from app.engine.itr.tax_compute import IncomeBuckets, compute_return_tax

    buckets = IncomeBuckets(
        salary=1_872_500.0, other_interest=10_000.0, dividends=5_000.0,
        stcg_111a=100_000.0, ltcg_112a=50_000.0,
    )
    tax = asdict(compute_return_tax(buckets, "2025-26", ftc_inr=15_000.0))
    draft, _ = _rich_draft(tax=tax, foreign_income=[{
        "country": "UNITED STATES OF AMERICA", "tin": "123-45-6789",
        "dividends": 100_000.0, "tax_paid_abroad": 15_000.0,
        "tax_payable_inr": 30_000.0, "relief_section": "90",
    }])
    doc = _build(draft=draft)
    body = doc["ITR"]["ITR2"]

    row = body["ScheduleFSI"]["ScheduleFSIDtls"][0]
    assert row["CountryName"] == "UNITED STATES OF AMERICA"
    assert row["CountryCodeExcludingIndia"] == "2"
    assert row["IncOthSrc"] == {
        "IncFrmOutsideInd": 100_000, "TaxPaidOutsideInd": 15_000,
        "TaxPayableinInd": 30_000, "TaxReliefinInd": 15_000,
    }

    tr1 = body["ScheduleTR1"]
    assert tr1["TotalTaxPaidOutsideIndia"] == 15_000
    assert tr1["TotalTaxReliefOutsideIndia"] == 15_000
    assert tr1["TaxReliefOutsideIndiaDTAA"] == 15_000
    assert tr1["TaxReliefOutsideIndiaNotDTAA"] == 0

    ctl = body["PartB_TTI"]["ComputationOfTaxLiability"]
    assert ctl["TaxRelief"] == {
        "Section89": 0, "Section90": 15_000, "Section91": 0, "TotTaxRelief": 15_000,
    }
    _assert_schema_valid(doc)


def test_no_foreign_income_omits_fsi_tr1_and_the_relief_cell():
    doc = _build()
    body = doc["ITR"]["ITR2"]
    assert "ScheduleFSI" not in body
    assert "ScheduleTR1" not in body
    assert "TaxRelief" not in body["PartB_TTI"]["ComputationOfTaxLiability"]
    _assert_schema_valid(doc)



# ── Schedule VIA — Chapter VI-A (old regime only) ─────────────────────────────

def _via_draft(deduction=150_000.0):
    return _draft(
        buckets={"salary": 1_000_000.0, "other_interest": 10_000.0, "dividends": 5_000.0},
        tax={"chapter_via_inr": deduction, "regime": "old"},
    )


def _via_input(**sections):
    return _input(salary=[Form16SummaryIn(
        gross_salary=2_000_000.0, standard_deduction=75_000.0,
        chapter_via=sections or {"Section80C": 100_000.0, "Section80D": 50_000.0},
    )])


def test_a_new_regime_return_omits_schedule_via():
    body = _build()["ITR"]["ITR2"]
    assert "ScheduleVIA" not in body
    assert body["PartB-TI"]["DeductionsUnderScheduleVIA"] == 0
    assert body["PartB-TI"]["TotalIncome"] == body["PartB-TI"]["GrossTotalIncome"]


def test_old_regime_deductions_reach_schedule_via_and_reduce_total_income():
    doc = _build(_via_input(), _via_draft(160_000.0))
    _assert_schema_valid(doc)
    body = doc["ITR"]["ITR2"]
    via = body["ScheduleVIA"]
    assert via["UsrDeductUndChapVIA"]["Section80C"] == 100_000
    assert via["UsrDeductUndChapVIA"]["Section80D"] == 50_000
    assert via["UsrDeductUndChapVIA"]["TotalChapVIADeductions"] == 160_000
    assert via["DeductUndChapVIA"]["Section80G"] == 0
    assert via["DeductUndChapVIA"]["TotalChapVIADeductions"] == 160_000

    ti = body["PartB-TI"]
    assert ti["DeductionsUnderScheduleVIA"] == 160_000
    assert ti["TotalIncome"] == ti["GrossTotalIncome"] - 160_000
    assert ti["AggregateIncome"] == ti["TotalIncome"]


def test_an_unknown_chapter_via_section_is_refused():
    inp = _via_input(Section80ZZZ=1_000.0)
    with pytest.raises(ValueError, match="Section80ZZZ"):
        _build(inp, _via_draft(1_000.0))


def test_a_claim_beyond_the_income_shows_the_claim_and_the_smaller_allowance():
    via = _build(_via_input(Section80C=150_000.0), _via_draft(100_000.0))["ITR"]["ITR2"]["ScheduleVIA"]
    assert via["UsrDeductUndChapVIA"]["Section80C"] == 150_000
    assert via["DeductUndChapVIA"]["TotalChapVIADeductions"] == 100_000


def test_a_tax_figure_using_more_than_the_limits_allow_is_refused():
    with pytest.raises(ValueError, match="allowable"):
        _build(_via_input(Section80C=150_000.0), _via_draft(300_000.0))


def test_taxable_epf_interest_has_its_own_line():
    doc = _build(draft=_draft(buckets={"other_interest": 30_000.0, "dividends": 0.0}, provident_fund_interest=12_345.0))
    other = doc["ITR"]["ITR2"]["ScheduleOS"]["IncOthThanOwnRaceHorse"]
    assert (other["IntrstSec10XIIFirstProviso"], other["IntrstFrmTermDeposit"], other["InterestGross"]) == (12_345, 7_655, 30_000)
    _assert_schema_valid(doc)
