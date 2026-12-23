"""ITR-1 builder: schema-driven skeleton + overlays, validated for real.

These tests build a draft through ``assemble_draft`` (so the tax figures are the
engine's own) and then assert the ITR-1 mapping and schema validity against the
**bundled** AY 2026-27 ITR-1 schema.
"""
from datetime import date
from pathlib import Path

import pytest
from jsonschema import Draft4Validator

from app.engine.itr import schema_loader
from app.engine.itr.builders import get_builder
from app.engine.itr.builders.itr1_ay2026 import Itr1BuilderAY2026
from app.engine.itr.schema_loader import load_itr_schema
from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import assemble_draft

EMPTY_SUMMARY = {
    "stcg": {"assets": []},
    "ltcg": {"assets": []},
    "interest": {"assets": []},
    "carryforward_balances": {"stcl": [], "ltcl": []},
}


def _input(**kw) -> ReturnInput:
    base = dict(
        member_id=1, fy_label="2025-26", ay_label="2026-27",
        pan="ABCPE1234F", name="Test Taxpayer", dob="1985-04-12",
        salary=[Form16SummaryIn(
            employer_name="Acme Ltd", employer_tan="BLRA00000Z", gross_salary=2_000_000.0,
            exemptions_10=50_000.0, standard_deduction=75_000.0,
            professional_tax=2_500.0, tds=150_000.0,
        )],
        other_income={"savings_interest": 10_000.0},
        address={"line1": "1 Test Road", "line2": "Indiranagar", "city": "Bengaluru",
                 "state_code": "29", "mobile": "9876543210", "email": "a@b.co"},
    )
    base.update(kw)
    return ReturnInput(**base)


def _draft_and_input(**kw):
    inp = _input(**kw)
    return assemble_draft(inp, EMPTY_SUMMARY), inp


def _build(draft=None, inp=None) -> dict:
    if draft is None:
        draft, inp = _draft_and_input()
    return Itr1BuilderAY2026().build(draft, inp, generated_on=date(2026, 7, 1))


def _body(doc: dict) -> dict:
    return doc["ITR"]["ITR1"]


def _assert_valid(doc: dict) -> None:
    schema = load_itr_schema("2026-27", "ITR-1")
    errors = [e for e in Draft4Validator(schema).iter_errors(doc)]
    assert not errors, "\n".join(
        f"{list(e.path)}: {e.message}" for e in errors[:10]
    )


# ── registry + schema gate ────────────────────────────────────────────────────

def test_registry_resolves_itr1_for_ay2026():
    assert get_builder("ITR-1", "2026-27").form == "ITR-1"


def test_a_missing_itr1_schema_is_refused(monkeypatch, tmp_path):
    (tmp_path / "AY2026-27").mkdir()   # the AY exists, but ITR-1 is not in it
    monkeypatch.setattr(schema_loader, "SCHEMA_ROOT", tmp_path)
    schema_loader.load_itr_schema.cache_clear()
    try:
        draft, inp = _draft_and_input()
        with pytest.raises(schema_loader.MissingItrSchemaError, match="ITR-1"):
            Itr1BuilderAY2026().build(draft, inp)
    finally:
        schema_loader.load_itr_schema.cache_clear()


# ── the document ──────────────────────────────────────────────────────────────

def test_a_simple_salary_return_builds_a_valid_itr1():
    doc = _build()
    assert set(doc) == {"ITR"}
    assert "ITR1" in doc["ITR"]
    _assert_valid(doc)


def test_identity_and_filing_status():
    draft, inp = _draft_and_input()
    body = _body(_build(draft, inp))
    personal = body["PersonalInfo"]
    assert personal["AssesseeName"] == {"SurNameOrOrgName": "Test Taxpayer"}
    assert personal["PAN"] == "ABCPE1234F"
    assert personal["DOB"] == "1985-04-12"
    assert personal["Address"]["StateCode"] == "29"
    assert personal["Address"]["MobileNo"] == 9876543210
    assert personal["SecondaryAdd"] == "N"

    filing = body["FilingStatus"]
    assert filing["ReturnFileSec"] == 11
    assert filing["OptOutNewTaxRegime"] == "N"      # the default is the new regime
    assert filing["ItrFilingDueDate"] == "2026-07-31"
    assert body["Form_ITR1"]["FormName"] == "ITR-1"
    assert body["Form_ITR1"]["AssessmentYear"] == "2026"


def test_salary_and_other_income_lines():
    body = _body(_build())
    ti = body["ITR1_IncomeDeductions"]
    assert ti["Salary"] == 2_000_000
    assert ti["GrossSalary"] == 2_000_000
    assert ti["AllwncExemptUs10"] == {"TotalAllwncExemptUs10": 50_000}
    assert ti["NetSalary"] == 1_950_000
    assert ti["DeductionUs16ia"] == 75_000
    assert ti["ProfessionalTaxUs16iii"] == 0      # not deductible under s.115BAC
    assert ti["DeductionUs16"] == 75_000
    assert ti["IncomeFromSal"] == 1_875_000
    assert ti["IncomeOthSrc"] == 10_000
    assert ti["GrossTotIncome"] == 1_885_000
    # No 112A gain, and no Chapter VI-A claim in the new regime.
    assert ti["GrossTotIncomeIncLTCG112A"] == 1_885_000
    assert ti["TotalIncome"] == 1_885_000
    assert ti["DeductUndChapVIA"]["TotalChapVIADeductions"] == 0


def test_tax_computation_and_refund_lines():
    body = _body(_build())
    # Hand-checked new-regime tax on 18,85,000: 20,000 (4-8L @5%) + 40,000
    # (8-12L @10%) + 60,000 (12-16L @15%) + 57,000 (16-18.85L @20%) = 177,000.
    tc = body["ITR1_TaxComputation"]
    assert tc["Rebate87A"] == 0
    assert tc["TotalTaxPayable"] == 177_000
    assert tc["TaxPayableOnRebate"] == 177_000
    assert tc["EducationCess"] == 7_080
    assert tc["GrossTaxLiability"] == 184_080
    assert tc["NetTaxLiability"] == 184_080
    assert tc["TotalIntrstPay"] == 0
    assert tc["TotTaxPlusIntrstPay"] == 184_080

    paid = body["TaxPaid"]["TaxesPaid"]
    assert paid["TDS"] == 150_000
    assert paid["TotalTaxesPaid"] == 150_000
    # TDS falls short of the liability, so there is a balance payable and no refund.
    assert body["TaxPaid"]["BalTaxPayable"] == 34_080
    assert body["Refund"]["RefundDue"] == 0


def test_a_refund_when_tds_exceeds_the_liability():
    draft, inp = _draft_and_input(salary=[Form16SummaryIn(
        employer_tan="BLRA00000Z", gross_salary=2_000_000.0, standard_deduction=75_000.0, tds=250_000.0,
    )])
    body = _body(_build(draft, inp))
    liability = body["ITR1_TaxComputation"]["TotTaxPlusIntrstPay"]
    assert body["TaxPaid"]["TaxesPaid"]["TotalTaxesPaid"] == 250_000
    assert body["TaxPaid"]["BalTaxPayable"] == 0
    assert body["Refund"]["RefundDue"] == 250_000 - liability

    # ...and the reverse when TDS falls short.
    draft2, inp2 = _draft_and_input(salary=[Form16SummaryIn(
        employer_tan="BLRA00000Z", gross_salary=2_000_000.0, standard_deduction=75_000.0, tds=1_000.0,
    )])
    body2 = _body(_build(draft2, inp2))
    assert body2["Refund"]["RefundDue"] == 0
    assert body2["TaxPaid"]["BalTaxPayable"] == (
        body2["ITR1_TaxComputation"]["TotTaxPlusIntrstPay"] - 1_000
    )


def test_verification_includes_the_required_place():
    body = _body(_build())
    ver = body["Verification"]
    assert ver["Declaration"]["AssesseeVerPAN"] == "ABCPE1234F"
    assert ver["Declaration"]["AssesseeVerName"] == "Test Taxpayer"
    assert ver["Capacity"] == "S"
    assert ver["Place"] == "Bengaluru"


# ── 112A ──────────────────────────────────────────────────────────────────────

def test_no_112a_gain_omits_the_ltcg_schedule():
    assert "LTCG112A" not in _body(_build())


def test_a_112a_gain_within_the_exemption_is_reported():
    summary = {
        **EMPTY_SUMMARY,
        "ltcg": {"assets": [{
            "gain": 100_000.0, "ltcg_exempt_eligible": True,
            "asset_name": "Reliance", "isin": "INE002A01018",
            "ltcg_lots": [{
                "buy_date": "2023-01-01", "sell_date": "2025-06-01",
                "units": 100.0, "buy_price_per_unit": 500.0,
                "sell_price_per_unit": 600.0, "jan31_2018_price": None,
            }],
        }]},
    }
    inp = _input()
    draft = assemble_draft(inp, summary)
    assert draft.form == "ITR1"
    body = _body(Itr1BuilderAY2026().build(draft, inp))
    assert body["LTCG112A"] == {
        "TotSaleCnsdrn": 60_000, "TotCstAcqisn": 50_000, "LongCap112A": 10_000,
    }
    assert body["ITR1_IncomeDeductions"]["GrossTotIncomeIncLTCG112A"] == 1_895_000


# ── Chapter VI-A (old regime) ─────────────────────────────────────────────────

def test_old_regime_chapter_via_reaches_the_form_and_the_tax():
    draft, inp = _draft_and_input(
        regime="old",
        salary=[Form16SummaryIn(
            employer_tan="BLRA00000Z", gross_salary=2_000_000.0, exemptions_10=50_000.0,
            standard_deduction=75_000.0, professional_tax=2_500.0, tds=150_000.0,
            chapter_via={"Section80C": 150_000.0},
        )],
    )
    body = _body(_build(draft, inp))
    ti = body["ITR1_IncomeDeductions"]
    assert ti["UsrDeductUndChapVIA"]["Section80C"] == 150_000
    assert ti["DeductUndChapVIA"]["Section80C"] == 150_000
    assert ti["DeductUndChapVIA"]["TotalChapVIADeductions"] == 160_000    # with 80TTA on savings interest
    # The deduction is what the tax engine actually applied, so TotalIncome agrees.
    assert ti["TotalIncome"] == 1_907_500 - draft.tax["chapter_via_inr"]
    assert body["FilingStatus"]["OptOutNewTaxRegime"] == "Y"
    _assert_valid(_build(draft, inp))


def test_the_new_regime_shows_no_chapter_via_deduction():
    draft, inp = _draft_and_input(
        salary=[Form16SummaryIn(
            employer_tan="BLRA00000Z", gross_salary=2_000_000.0, standard_deduction=75_000.0,
            chapter_via={"Section80C": 150_000.0},
        )],
    )
    body = _body(_build(draft, inp))
    ti = body["ITR1_IncomeDeductions"]
    assert ti["UsrDeductUndChapVIA"]["Section80C"] == 0
    # s.115BAC forgoes the deduction, so the claim changes nothing: 1,925,000 of
    # salary + 10,000 of interest is the whole total income.
    assert ti["TotalIncome"] == 1_935_000
    assert ti["DeductUndChapVIA"]["TotalChapVIADeductions"] == 0


def test_an_unknown_chapter_via_section_is_refused():
    draft, inp = _draft_and_input(
        regime="old",
        salary=[Form16SummaryIn(
            employer_tan="BLRA00000Z", gross_salary=2_000_000.0, standard_deduction=75_000.0,
            chapter_via={"Section80XYZ": 1_000.0},
        )],
    )
    with pytest.raises(ValueError, match="Section80XYZ"):
        _build(draft, inp)


# ── eligibility guard ─────────────────────────────────────────────────────────

def test_short_term_gains_are_refused():
    inp = _input()
    summary = {**EMPTY_SUMMARY, "stcg": {"assets": [
        {"gain": 10_000.0, "is_slab": False}
    ]}}
    draft = assemble_draft(inp, summary)
    with pytest.raises(ValueError, match="ITR-2"):
        Itr1BuilderAY2026().build(draft, inp)


def test_foreign_income_is_refused():
    draft, inp = _draft_and_input(foreign={"dividends": 5_000.0, "tax_paid_abroad": 500.0})
    with pytest.raises(ValueError, match="foreign"):
        _build(draft, inp)


def test_a_112a_gain_above_the_limit_is_refused():
    draft, inp = _draft_and_input()
    # Force the fact the selector would never produce, to prove the guard fires.
    draft.gross = {**draft.gross, "ltcg_112a": 200_000.0}
    with pytest.raises(ValueError, match="1.25L"):
        _build(draft, inp)


def test_taxable_epf_interest_has_its_own_line():
    inp = _input()
    summary = {**EMPTY_SUMMARY, "interest": {"assets": [{"asset_type": "FD", "interest": 5_000.0},
                                                       {"asset_type": "EPF", "interest": 12_345.4}]}}
    doc = _build(assemble_draft(inp, summary), inp)
    rows = _body(doc)["ITR1_IncomeDeductions"]["OthersInc"]["OthersIncDtlsOthSrc"]
    assert {r["OthSrcNatureDesc"]: r["OthSrcOthAmount"] for r in rows} == {"SAV": 10_000, "IFD": 5_000, "10(12)(iP)": 12_345}
    _assert_valid(doc)
