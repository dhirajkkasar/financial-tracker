"""Tax already paid: bank TDS, TCS and challans, on both forms."""
import copy

import pytest

from app.engine.itr.builders import get_builder
from app.engine.itr.schema_validation import validate_itr_json
from app.schemas.itr_models import ChallanIn, OtherIncomeIn, ReturnInput, TcsCreditIn, TdsCreditIn
from app.services.itr_assembler import assemble_draft

BANK = dict(deductor_name="Test Bank", tan="BLRA00000Z", section="194A",
            gross_amount=150_000.0, tds=15_000.0)
TCS = dict(collector_name="Test Travel", tan="BLRA00000Z", amount=2_000.0)
ADVANCE = dict(bsr_code="0000001", date="2026-03-15", serial="00012", amount=3_000.0)
SELF = dict(bsr_code="0000001", date="2026-07-20", serial="62990", amount=500.0)


def _draft(pan="ABCPE1234F", interest=150_000.0, **kw):
    inp = ReturnInput(
        member_id=1, fy_label="2025-26", ay_label="2026-27", pan=pan, name="Test",
        verification={"name": "K", "pan": "ABCPE1234F"},
        **{"tds_credits": [TdsCreditIn(**BANK)], **kw})
    return assemble_draft(inp, {
        "stcg": {"assets": []}, "ltcg": {"assets": []},
        "interest": {"assets": [{"interest": interest}]}}), inp


def _build(pan, form, **kw):
    d, inp = _draft(pan, **kw)
    assert d.blockers == []
    doc = get_builder(form, "2026-27").build(d, inp)
    report = validate_itr_json(doc, "2026-27", form)
    assert report.ok, report.render()
    return doc["ITR"][form.replace("-", "")]


ALL = dict(tcs_credits=[TcsCreditIn(**TCS)], challans=[ChallanIn(**ADVANCE), ChallanIn(**SELF)])
PAID = {"TDS": 15_000, "TCS": 2_000, "AdvanceTax": 3_000, "SelfAssessmentTax": 500,
        "TotalTaxesPaid": 20_500}


def test_itr1_refunds_bank_tds_when_no_tax_is_due():
    b = _build("ABCPE1234F", "ITR-1", **ALL)
    assert b["TaxPaid"]["TaxesPaid"] == PAID
    assert (b["TaxPaid"]["BalTaxPayable"], b["Refund"]["RefundDue"]) == (0, 20_500)
    row = b["TDSonOthThanSals"]["TDSonOthThanSal"][0]
    assert (row["TDSSection"], row["AmtForTaxDeduct"], row["DeductedYr"]) == ("94A", 150_000, "2025")
    assert b["TDSonOthThanSals"]["TotalTDSonOthThanSals"] == 15_000
    assert b["ScheduleTCS"]["TotalSchTCS"] == 2_000
    assert b["TaxPayments"]["TotalTaxPayments"] == 3_500


def test_itr2_refunds_the_huf_the_same_way():
    b = _build("ABCHE1234F", "ITR-2", **ALL)
    assert b["PartB_TTI"]["TaxPaid"]["TaxesPaid"] == PAID
    assert b["PartB_TTI"]["Refund"]["RefundDue"] == 20_500
    row = b["ScheduleTDS2"]["TDSOthThanSalaryDtls"][0]
    assert (row["TDSSection"], row["HeadOfIncome"], row["GrossAmount"]) == ("94A", "OS", 150_000)
    assert row["TaxDeductCreditDtls"]["TaxClaimedOwnHands"] == 15_000
    assert b["ScheduleTCS"]["TotalSchTCS"] == 2_000
    assert b["ScheduleIT"]["TaxPayment"][0]["SrlNoOfChaln"] == 12


@pytest.mark.parametrize("change, hint", [
    ({"tan": "BAD"}, "TAN"),
    ({"section": "999Z"}, "section"),
    ({"tds": 200_000.0}, "more than"),
    ({"deductor_name": ""}, "name"),
])
def test_an_unusable_tds_row_blocks_generation(change, hint):
    d, _ = _draft(tds_credits=[TdsCreditIn(**{**BANK, **change})])
    assert any(hint in b for b in d.blockers), d.blockers


@pytest.mark.parametrize("change", [{"bsr_code": "1"}, {"date": "2024-01-01"}, {"date": "x"},
                                    {"serial": ""}, {"serial": "123456"}])
def test_an_unusable_challan_blocks_generation(change):
    d, _ = _draft(challans=[ChallanIn(**{**SELF, **change})])
    assert any("challan" in b.lower() for b in d.blockers)


def test_income_the_deductor_reported_but_the_return_lacks_is_flagged():
    # Claiming the TDS on income that was not declared invites a notice.
    d, _ = _draft(interest=100_000.0)
    assert any("50,000" in w and "interest" in w for w in d.warnings), d.warnings
    d, _ = _draft(tds_credits=[TdsCreditIn(**{**BANK, "section": "194", "gross_amount": 9_000.0, "tds": 900.0})],
                  other_income=OtherIncomeIn(dividends=9_000.0))
    assert not any("deductors" in w for w in d.warnings)


def test_validation_catches_taxes_paid_that_do_not_match_their_schedules():
    d, inp = _draft()
    for form, path in (("ITR-1", ("TaxPaid",)), ("ITR-2", ("PartB_TTI", "TaxPaid"))):
        doc = copy.deepcopy(get_builder(form, "2026-27").build(d, inp))
        node = doc["ITR"][form.replace("-", "")]
        for p in path:
            node = node[p]
        node["TaxesPaid"]["TDS"] += 1
        assert not validate_itr_json(doc, "2026-27", form).ok


@pytest.mark.parametrize("typed, stored", [("20260315", "2026-03-15"), (" 2026-03-15 ", "2026-03-15"), ("", ""), ("15/03/2026", "15/03/2026")])
def test_a_challan_date_is_kept_the_way_the_form_wants_it(typed, stored):
    assert ChallanIn(date=typed).date == stored


def test_march_tax_is_advance_tax_however_its_date_was_written():
    b = _build("ABCPE1234F", "ITR-2", challans=[ChallanIn(**{**ADVANCE, "date": "20260315"})])
    paid = b["PartB_TTI"]["TaxPaid"]["TaxesPaid"]
    assert (paid["AdvanceTax"], paid["SelfAssessmentTax"]) == (ADVANCE["amount"], 0)
