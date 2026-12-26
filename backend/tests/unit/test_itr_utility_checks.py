"""What the department's utility insists on, though the schema does not.

Found by importing a generated return: it was valid by the schema, yet the utility
dropped the employer's NPS and refused to confirm Part A.
"""
import pytest

from app.engine.itr.builders import get_builder
from app.engine.itr.deductions import allowed_for, employer_nps
from app.engine.itr.form_selector import FormSelectionInput, select_form
from app.engine.itr.identity import missing_facts
from app.engine.itr.schema_loader import load_itr_schema
from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import assemble_draft
from jsonschema import Draft4Validator
from tests.factories import ITR_IDENTITY

NO_GAINS = {"stcg": {"assets": []}, "ltcg": {"assets": []}, "interest": {"assets": []},
            "carryforward_balances": {"stcl": [], "ltcl": []}}


def _inp(pan="ABCPE1234F", **kw):
    return ReturnInput(member_id=1, fy_label="2025-26", ay_label="2026-27", pan=pan, name="Test Person", **ITR_IDENTITY, **kw)


def _job(**kw):
    return Form16SummaryIn(**({
        "employer_name": "Acme", "employer_tan": "BLRA00000Z", "gross_salary": 6_000_000.0, "perquisites": 1_000_000.0,
        "chapter_via": {"Section80CCDEmployer": 100_000.0}} | kw))


def _itr2(inp):
    doc = get_builder("ITR-2", "2026-27").build(assemble_draft(inp, NO_GAINS), inp)
    assert not list(Draft4Validator(load_itr_schema("2026-27", "ITR-2")).iter_errors(doc))
    return doc["ITR"]["ITR2"]


def _pay(body, i=0):
    rows = body["ScheduleS"]["Salaries"][i]["Salarys"]["NatureOfSalary"]["OthersIncDtls"]
    return {r["NatureDesc"]: r["OthAmount"] for r in rows}


# ── employer's NPS: 14% of basic pay and dearness allowance (validation rule 598) ──

def test_salary_is_split_into_basic_pay_employer_nps_and_the_rest():
    assert _pay(_itr2(_inp(salary=[_job(basic_salary=2_000_000.0)]))) == {"1": 2_000_000, "8": 100_000, "OTH": 2_900_000}


def test_a_claim_typed_on_the_return_is_part_of_the_salary_too():
    inp = _inp(salary=[_job(basic_salary=2_000_000.0, chapter_via={})], deductions={"other": {"Section80CCDEmployer": 80_000}})
    assert _pay(_itr2(inp)) == {"1": 2_000_000, "8": 80_000, "OTH": 2_920_000}


def test_the_parts_never_exceed_the_salary():
    assert _pay(_itr2(_inp(salary=[_job(basic_salary=5_000_000.0)]))) == {"1": 5_000_000}


def test_without_basic_pay_the_salary_stays_one_line():
    assert _pay(_itr2(_inp(salary=[_job(chapter_via={})]))) == {"OTH": 5_000_000}


def test_the_limit_is_a_share_of_basic_pay():
    inp = _inp(salary=[_job(basic_salary=500_000.0)])
    assert allowed_for(inp, "new") == {"Section80CCDEmployer": 70_000}
    assert allowed_for(inp, "old")["Section80CCDEmployer"] == 50_000


def test_an_employer_without_nps_does_not_raise_the_limit_while_its_basic_pay_is_unknown():
    inp = _inp(salary=[_job(basic_salary=500_000.0), _job(employer_tan="BLRB00000Z", chapter_via={})])
    assert allowed_for(inp, "new") == {"Section80CCDEmployer": 70_000}


def test_the_return_waits_for_basic_pay_when_nps_is_claimed():
    draft = assemble_draft(_inp(salary=[_job()]), NO_GAINS)
    assert any("basic pay" in b and "Acme" in b for b in draft.blockers)
    assert not any("basic pay" in b for b in assemble_draft(_inp(salary=[_job(basic_salary=2_000_000.0)]), NO_GAINS).blockers)
    assert not any("basic pay" in b for b in assemble_draft(_inp(salary=[_job(chapter_via={})]), NO_GAINS).blockers)


def test_basic_pay_above_the_salary_is_refused():
    draft = assemble_draft(_inp(salary=[_job(basic_salary=5_500_000.0)]), NO_GAINS)
    assert any("basic pay" in b and "more than" in b for b in draft.blockers)


def test_itr1_has_no_cell_for_basic_pay_so_it_is_only_a_warning():
    draft = assemble_draft(_inp(salary=[_job(gross_salary=2_000_000.0, perquisites=0.0)]), NO_GAINS)
    assert draft.form == "ITR1" and draft.blockers == []
    assert any("basic pay" in w for w in draft.warnings)


# ── Part A ────────────────────────────────────────────────────────────────────

def test_part_a_answers_every_question():
    body = _itr2(_inp(salary=[_job(chapter_via={})]))
    status = body["PartA_GEN1"]["FilingStatus"]
    assert status["ConditionsResStatus"] == "1"
    assert [status[k] for k in ("CompDirectorPrvYrFlg", "HeldUnlistedEqShrPrYrFlg", "AsseseeRepFlg", "PortugeseCC5A",
                                "BenefitUs115HFlg")] == ["N"] * 5
    person = body["PartA_GEN1"]["PersonalInfo"]
    assert person["SecondaryAdd"] == "Y"                    # the same as the first one
    assert person["AlternateAddress"]["PinCode"] == person["Address"]["PinCode"]


def test_what_the_taxpayer_answers_is_used():
    inp = _inp(salary=[_job(chapter_via={})], residence_condition="2", company_director=True, unlisted_shares=True)
    status = _itr2(inp)["PartA_GEN1"]["FilingStatus"]
    assert (status["ConditionsResStatus"], status["CompDirectorPrvYrFlg"], status["HeldUnlistedEqShrPrYrFlg"]) == ("2", "Y", "Y")
    assert sum("official utility" in w for w in assemble_draft(inp, NO_GAINS).warnings) == 2


def test_an_huf_has_no_residence_condition():
    inp = _inp(pan="ABCHE1234F")
    inp.verification = {"father_name": "Test Father", "name": "Test Karta", "pan": "ABCPE1234F"}
    assert "ConditionsResStatus" not in _itr2(inp)["PartA_GEN1"]["FilingStatus"]


def test_a_not_ordinary_resident_must_say_which_condition():
    assert any("resident" in m for m in missing_facts(_inp(residential_status="NOR")))
    assert not any("resident" in m for m in missing_facts(_inp(residential_status="NOR", residence_condition="3")))
    assert not any("resident" in m for m in missing_facts(_inp(residential_status="NRI")))


@pytest.mark.parametrize("fact", ["company_director", "unlisted_shares"])
def test_directors_and_holders_of_unlisted_shares_cannot_use_itr1(fact):
    draft = assemble_draft(_inp(salary=[_job(gross_salary=900_000.0, perquisites=0, chapter_via={})], **{fact: True}), NO_GAINS)
    assert draft.form == "ITR2"


def test_the_selector_names_the_director():
    assert "director" in select_form(FormSelectionInput(is_director=True)).reasons[0].lower()


def test_schedule_al_without_property_says_what_the_utility_will_ask():
    al = {"confirmed_fy": "2025-26", "cash": 1000}
    inp = _inp(salary=[_job(gross_salary=12_000_000.0, chapter_via={})], assets_liabilities=al)
    assert any("immovable" in w for w in assemble_draft(inp, NO_GAINS).warnings)
    al["immovable"] = [{"description": "Flat", "line1": "1", "area": "A", "city": "Pune", "state_code": "27", "pin": 411001, "amount": 1}]
    assert not any("immovable" in w for w in assemble_draft(_inp(salary=inp.salary, assets_liabilities=al), NO_GAINS).warnings)


def test_a_typed_total_is_shared_out_once_between_two_employers():
    """Both Form 16s report the same contribution, so the total was typed."""
    inp = _inp(salary=[_job(basic_salary=2_000_000.0), _job(employer_tan="BLRB00000Z", basic_salary=2_000_000.0)],
               deductions={"other": {"Section80CCDEmployer": 100_000}})
    body = _itr2(inp)
    assert _pay(body, 0)["8"] == 100_000 and "8" not in _pay(body, 1)


@pytest.mark.parametrize("typed, shares", [(None, [100_000, 100_000]), (150_000, [100_000, 50_000]), (230_000, [130_000, 100_000])])
def test_employer_nps_shares_add_up_to_the_claim(typed, shares):
    other = {"Section80CCDEmployer": typed} if typed else {}
    assert employer_nps(_inp(salary=[_job(), _job()], deductions={"other": other})) == shares
