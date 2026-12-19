"""No made-up taxpayer details may reach a generated file."""
import pytest

from app.engine.itr.builders import get_builder
from app.engine.itr.identity import missing_facts
from app.engine.itr.schema_validation import validate_itr_json
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import assemble_draft
from tests.factories import ITR_IDENTITY

KARTA = {"name": "Test Karta", "pan": "ABCPE1234F", "father_name": "Karta Father"}


def _inp(pan="ABCPE1234F", **kw):
    return ReturnInput(**{"member_id": 1, "fy_label": "2025-26", "ay_label": "2026-27", "pan": pan,
                          "name": "Asha Test", **ITR_IDENTITY, **kw})


def test_complete_details_pass():
    assert missing_facts(_inp()) == []
    assert missing_facts(_inp(pan="ABCHE1234F", aadhaar="", verification=KARTA)) == []


def test_an_empty_return_lists_everything_it_needs():
    text = "\n".join(missing_facts(ReturnInput(member_id=1, fy_label="2025-26", ay_label="2026-27")))
    for fact in ("PAN", "name", "date of birth", "Aadhaar", "address", "city", "state", "PIN", "mobile", "email",
                 "father", "bank account"):
        assert fact in text, fact


@pytest.mark.parametrize("change, hint", [
    ({"dob": "12/04/1985"}, "date of birth"),
    ({"aadhaar": "123"}, "Aadhaar"),
    ({"address": {**ITR_IDENTITY["address"], "mobile": "12345"}}, "mobile"),
    ({"address": {**ITR_IDENTITY["address"], "pin": 12}}, "PIN"),
    ({"address": {**ITR_IDENTITY["address"], "state_code": "Karnataka"}}, "state"),
    ({"bank_accounts": [{**ITR_IDENTITY["bank_accounts"][0], "is_refund_account": False}]}, "refund"),
    ({"bank_accounts": [{**ITR_IDENTITY["bank_accounts"][0], "ifsc": "BAD"}]}, "IFSC"),
])
def test_malformed_details_are_listed(change, hint):
    assert any(hint in m for m in missing_facts(_inp(**change))), missing_facts(_inp(**change))


@pytest.mark.parametrize("form", ["ITR-1", "ITR-2"])
def test_details_reach_the_form(form):
    inp = _inp(name="", first_name="Asha", middle_name="M", last_name="Test")
    d = assemble_draft(inp, {"stcg": {"assets": []}, "ltcg": {"assets": []}})
    doc = get_builder(form, "2026-27").build(d, inp)
    assert validate_itr_json(doc, "2026-27", form).ok
    b = doc["ITR"][form.replace("-", "")]
    personal = b["PersonalInfo"] if form == "ITR-1" else b["PartA_GEN1"]["PersonalInfo"]
    assert personal["AssesseeName"] == {"FirstName": "Asha", "MiddleName": "M", "SurNameOrOrgName": "Test"}
    assert personal["Address"]["PinCode"] == 560038
    assert personal["AadhaarCardNo"] == "999999990019"
    refund = b["Refund"] if form == "ITR-1" else b["PartB_TTI"]["Refund"]
    assert refund["BankAccountDtls"]["AddtnlBankDetails"] == [{
        "IFSCCode": "TEST0000001", "BankName": "Test Bank", "BankAccountNo": "123456789",
        "AccountType": "SB", "UseForRefund": "true"}]
    assert b["Verification"]["Declaration"]["AssesseeVerName"] == "Asha M Test"
