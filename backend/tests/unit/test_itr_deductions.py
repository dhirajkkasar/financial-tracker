"""Salary and Chapter VI-A as each regime allows them."""
import pytest

from app.engine.itr.deductions import allowed_for, claims, fit
from app.engine.itr.salary import salary_parts
from app.schemas.itr_models import Form16SummaryIn, ReturnInput
from app.services.itr_assembler import assemble_draft
from tests.factories import ITR_IDENTITY

NO_GAINS = {"stcg": {"assets": []}, "ltcg": {"assets": []}, "interest": {"assets": []},
            "carryforward_balances": {"stcl": [], "ltcl": []}}


def _inp(pan="ABCPE1234F", regime="old", **kw):
    return ReturnInput(member_id=1, fy_label="2025-26", ay_label="2026-27", pan=pan, name="Test Person",
                       regime=regime, **ITR_IDENTITY, **kw)


def _form(**kw):
    return Form16SummaryIn(**({"gross_salary": 2_000_000.0, "employer_tan": "BLRA00000Z"} | kw))


# ── salary ────────────────────────────────────────────────────────────────────

def test_standard_deduction_and_professional_tax_depend_on_the_regime():
    inp = _inp(salary=[_form(standard_deduction=75_000.0, professional_tax=2_500.0)])
    new, old = salary_parts(inp, "new"), salary_parts(inp, "old")
    assert (new.standard, new.professional, new.net) == (75_000, 0, 1_925_000)
    assert (old.standard, old.professional, old.net) == (50_000, 2_500, 1_947_500)


def test_two_employers_share_one_standard_deduction():
    inp = _inp(regime="new", salary=[_form(standard_deduction=75_000.0), _form(standard_deduction=75_000.0)])
    assert salary_parts(inp, "new").net == 3_925_000


def test_old_regime_exemptions_do_not_carry_into_the_new_one():
    form = _form(exemptions_10=300_000.0, opted_out_115bac=True)
    assert salary_parts(_inp(salary=[form]), "old").exempt == 300_000
    assert salary_parts(_inp(salary=[form]), "new").exempt == 0
    stated = form.model_copy(update={"exemptions_10_new_regime": 100_000.0})       # e.g. gratuity
    assert salary_parts(_inp(salary=[stated]), "new").exempt == 100_000
    d = assemble_draft(_inp(regime="new", salary=[form]), NO_GAINS)
    assert any("300,000" in w and "new regime" in w for w in d.warnings)


def test_the_comparison_uses_each_regimes_own_salary():
    d = assemble_draft(_inp(salary=[_form(standard_deduction=75_000.0, professional_tax=2_500.0)]), NO_GAINS)
    assert d.regime_comparison["new"]["total_income"] == 1_925_000
    assert d.regime_comparison["old"]["total_income"] == 1_947_500
    assert d.tax["total_tax_inr"] == d.regime_comparison["old"]["total_tax_inr"]


# ── limits ────────────────────────────────────────────────────────────────────

def _allowed(regime="old", pan="ABCPE1234F", **sections):
    inp = _inp(pan=pan, salary=[_form(gross_salary=1_000_000.0, chapter_via=sections)])
    return allowed_for(inp, regime)


def test_80c_80ccc_and_80ccd1_share_one_limit():
    a = _allowed(Section80C=100_000.0, Section80CCC=30_000.0, Section80CCDEmployeeOrSE=60_000.0, Section80CCD1B=70_000.0)
    assert (a["Section80C"], a["Section80CCC"], a["Section80CCDEmployeeOrSE"], a["Section80CCD1B"]) == (
        100_000, 30_000, 20_000, 50_000)


def test_employer_nps_is_limited_by_pay_and_regime():
    assert _allowed("new", Section80CCDEmployer=200_000.0) == {"Section80CCDEmployer": 140_000}
    assert _allowed("old", Section80CCDEmployer=200_000.0)["Section80CCDEmployer"] == 100_000


def test_sections_without_a_simple_limit_pass_through():
    assert _allowed(Section80E=400_000.0)["Section80E"] == 400_000


def test_80ttb_is_for_seniors_and_80tta_comes_from_savings_interest():
    assert "Section80TTB" not in _allowed(Section80TTB=50_000.0)
    inp = _inp(pan="ABCHE1234F", other_income={"savings_interest": 13_000})
    assert claims(inp) == {"Section80TTA": 13_000}
    assert allowed_for(inp, "old") == {"Section80TTA": 10_000}
    assert allowed_for(inp, "new") == {}


def test_an_huf_cannot_claim_what_only_individuals_get():
    inp = _inp(pan="ABCHE1234F", deductions={"other": {"Section80E": 50_000, "Section80CCD1B": 50_000}})
    assert allowed_for(inp, "old") == {}


# ── typed claims (no Form 16 needed) ──────────────────────────────────────────

CLAIMS = {
    "section_80c": [{"amount": 120_000, "reference": "POL-1"}, {"amount": 60_000, "reference": "PPF-2"}],
    "health": {"self_premium": 28_000, "self_insurer": "Test Insurer", "self_policy": "H-1",
               "parents_premium": 40_000, "parents_insurer": "Test Insurer", "parents_policy": "H-2",
               "parents_senior": True},
}


def test_typed_claims_are_limited_and_replace_the_form16_figure():
    inp = _inp(deductions=CLAIMS, salary=[_form(chapter_via={"Section80C": 100_000.0})])
    assert claims(inp) == {"Section80C": 180_000, "Section80D": 68_000}
    assert allowed_for(inp, "old") == {"Section80C": 150_000, "Section80D": 65_000}


def test_health_checkups_share_one_small_limit():
    health = {"self_premium": 10_000, "self_checkup": 4_000, "parents_premium": 10_000, "parents_checkup": 4_000}
    assert allowed_for(_inp(deductions={"health": health}), "old")["Section80D"] == 25_000


def test_deductions_stop_at_the_income_available():
    assert fit({"Section80C": 150_000, "Section80D": 25_000}, 160_000) == {"Section80C": 150_000, "Section80D": 10_000}


@pytest.mark.parametrize("pan, interest", [("ABCPE1234F", 900_000), ("ABCHE1234F", 900_000), ("ABCHE1234F", 100_000)])
def test_the_form_shows_the_claim_and_what_was_allowed(pan, interest):
    from app.engine.itr.builders.base import get_builder
    from app.engine.itr.schema_validation import validate_itr_json

    inp = _inp(pan=pan, deductions=CLAIMS, other_income={"other_interest": interest})
    inp.verification.update(name="Test Karta", pan="ABCPE1234F")       # signs for the HUF
    d = assemble_draft(inp, NO_GAINS)
    doc = get_builder(f"ITR-{d.form[-1]}", "2026-27").build(d, inp)
    body = next(iter(doc["ITR"].values()))
    via = body.get("ScheduleVIA") or body["ITR1_IncomeDeductions"]
    total = min(215_000, interest)
    assert via["UsrDeductUndChapVIA"]["TotalChapVIADeductions"] == 248_000
    assert via["DeductUndChapVIA"]["TotalChapVIADeductions"] == d.tax["chapter_via_inr"] == total
    assert body["Schedule80C"]["TotalAmt"] == 180_000
    assert body["Schedule80D"]["Sec80DSelfFamSrCtznHealth"]["EligibleAmountOfDedn"] == 65_000
    assert validate_itr_json(doc, "2026-27", f"ITR-{d.form[-1]}").ok


def test_missing_policy_numbers_and_unsupported_schedules_are_pointed_out():
    inp = _inp(salary=[_form(chapter_via={"Section80C": 50_000.0, "Section80G": 5_000.0})])
    w = "\n".join(assemble_draft(inp, NO_GAINS).warnings)
    assert "80C" in w and "80G" in w
