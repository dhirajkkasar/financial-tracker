"""A made-up ITR-2 rebuilt from its own facts, and tampered with."""
import copy

import pytest

from app.engine.itr.builders import get_builder
from app.engine.itr.schema_validation import validate_itr_json
from app.schemas.itr_models import ReturnInput
from app.services.itr_assembler import assemble_draft
from tests.factories import ITR_IDENTITY
from tests.filed_return import differences, rebuild


@pytest.fixture(scope="module")
def doc():
    inp = ReturnInput.model_validate({
        **ITR_IDENTITY, "member_id": 1, "fy_label": "2025-26", "ay_label": "2026-27", "pan": "ABCPE1234F",
        "salary": [{"employer_name": "Acme", "employer_tan": "BLRA00000Z", "gross_salary": 11_000_000,
                    "perquisites": 2_000_000, "tds": 3_000_000, "chapter_via": {"Section80CCDEmployer": 90_000}}],
        "other_income": {"savings_interest": 9_000, "term_deposit_interest_override": 41_000, "dividends": 3_000,
                         "dividend_quarters": {"Upto15Of6": 1_000, "Up16Of9To15Of12": 2_000}},
        "challans": [{"bsr_code": "0510002", "date": "2026-07-01", "serial": "00012", "amount": 250_000}],
    })
    lot = {"buy_date": "2022-01-01", "sell_date": "2025-06-01", "units": 100.0, "buy_price_per_unit": 2_000.0,
           "sell_price_per_unit": 6_000.0, "jan31_2018_price": None}
    base = {"asset_name": "X", "asset_type": "MF", "is_slab": False, "ltcg_exempt_eligible": False, "ltcg_lots": []}
    draft = assemble_draft(inp, {
        "stcg": {"assets": [{**base, "gain": -60_000.0, "sale_value": 100_000.0}]},
        "ltcg": {"assets": [{**base, "gain": 400_000.0, "sale_value": 600_000.0, "ltcg_exempt_eligible": True,
                             "ltcg_lots": [lot]}]},
        "interest": {"assets": []},
        "carryforward_opening": {"stcl": [], "ltcl": [
            {"fy_label": "2022-23", "remaining_inr": 50_000.0, "date_of_filing": "2023-07-01"}]},
    })
    return get_builder("ITR-2", "2026-27").build(draft, inp)


def test_a_return_is_reproduced_from_its_own_facts(doc):
    report = validate_itr_json(doc, "2026-27")
    assert report.ok, report.render()
    body = doc["ITR"]["ITR2"]
    # Hand-worked: salary 10,925,000 + other 53,000 + gain 400,000 - 60,000 - 50,000, less 90,000 NPS.
    assert body["PartB-TI"]["TotalIncome"] == 11_178_000
    own = body["ScheduleOS"]["IncOthThanOwnRaceHorse"]
    assert (own["DividendOthThan22e"], own["GrossIncChrgblTaxAtAppRate"]) == (3_000, 53_000)
    assert differences(body, rebuild(body)) == []


@pytest.mark.parametrize("path, by", [
    ("ScheduleS.TotalGrossSalary", 1_000), ("ScheduleS.TotIncUnderHeadSalaries", 1_000), ("PartB-TI.Salaries", 1_000),
    ("ScheduleCYLA.Salary.IncCYLA.IncOfCurYrUnderThatHead", 1_000), ("PartB-TI.TotalIncome", 1_000),
    ("ScheduleBFLA.IncomeOfCurrYrAftCYLABFLA", 1_000), ("PartB-TI.IncFromOS.TotIncFromOS", 1_000),
    ("ScheduleOS.DividendIncUs115BBDA.DateRange.Upto15Of6", 1_000),
    ("PartB_TTI.TaxPaid.TaxesPaid.TotalTaxesPaid", 1_000),
])
def test_a_figure_that_does_not_tie_is_caught(doc, path, by):
    bad = copy.deepcopy(doc)
    node = bad["ITR"]["ITR2"]
    *parents, last = path.split(".")
    for p in parents:
        node = node[p]
    node[last] += by
    assert not validate_itr_json(bad, "2026-27").ok
