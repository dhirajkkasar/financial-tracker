"""Income the tracker cannot see (salary, rent, other), where it comes from, and the tax of people who have none."""
import pytest

from tests.integration.test_returns_consistency import _asset, _txn
from tests.integration.test_tax_estimate import _dividend, _estimate, _pay, _sold

FY = "2025-26"


def _member(client, pan="ABCDE1234F"):
    return client.post("/members", json={"pan": pan, "name": pan}).json()["id"]


@pytest.fixture
def member(client):
    return _member(client)


@pytest.fixture
def huf(client):
    return _member(client, "ABCHE1234F")


def _enter(client, member, fy=FY, **amounts):
    return client.put("/tax/income", json={"member_id": member, "fy": fy, "other_income": amounts})


def _total(client, member, amount, fy=FY):
    return client.put("/tax/income", json={"member_id": member, "fy": fy, "total_income_inr": amount})


def _form16(client, member, *gross, fy=FY):
    r = client.post("/itr/returns", json={"member_id": member, "fy": fy}).json()
    doc = {"salary": [{"employer_name": f"E{i}", "gross_salary": g} for i, g in enumerate(gross)]}
    assert client.put(f"/itr/returns/{r['id']}/input", json=doc).status_code == 200


def _lines(client, member, fy=FY):
    s, _ = _estimate(client, member, fy)
    return {l["kind"]: (l["amount_inr"], l["taxable_inr"], l["source"], l["fy"]) for l in s["other_income"]["lines"]}


# ── Nothing entered: what the tracker holds is the whole income ──

def test_investments_are_the_whole_income_when_nothing_else_is_known(client, member):
    _dividend(client, member, 170_000)
    s, rows = _estimate(client, member)
    assert (s["total_income_inr"], s["tracked_income_inr"], s["other_income"]["lines"]) == (170_000, 170_000, [])
    assert (rows["dividends"]["rate_pct"], rows["dividends"]["tax_inr"], s["estimate"]["total_tax_inr"]) == (0, 0, 0)


def test_income_that_spans_slabs_is_taxed_slab_by_slab(client, huf):
    _sold(client, huf, "US", "STOCK_US", "2025-05-01", "2025-06-01", 100_000, 1_100_000)      # +10,00,000 at slab
    s, rows = _estimate(client, huf)
    assert rows["stcg_slab"]["tax_inr"] == pytest.approx((400_000 * .05 + 200_000 * .10) * 1.04)
    assert rows["stcg_slab"]["rate_pct"] == 10


def test_equity_gains_use_the_free_slab_and_then_their_own_rate(client, member):
    _dividend(client, member, 100_000)
    _sold(client, member, "OLD", "STOCK_IN", "2023-01-02", "2025-06-02", 100_000, 725_000)    # +6,25,000, of which 1,25,000 exempt
    s, rows = _estimate(client, member)
    assert rows["ltcg_112a"]["taxable_inr"] == pytest.approx(200_000)                         # 3,00,000 of the slab was unused
    assert s["estimate"]["total_tax_inr"] == pytest.approx(200_000 * .125 * 1.04)


def test_a_loss_never_makes_the_income_negative(client, member):
    _sold(client, member, "DOWN", "STOCK_IN", "2025-04-02", "2025-06-02", 100_000, 40_000)
    _dividend(client, member, 1_000)
    s, _ = _estimate(client, member)
    assert (s["total_income_inr"], s["estimate"]["total_tax_inr"]) == (1_000, 0)


def test_tds_comes_back_when_no_tax_is_due(client, member):
    _dividend(client, member, 100_000)
    _pay(client, member, kind="TDS", amount_inr=10_000)
    e = _estimate(client, member)[0]["estimate"]
    assert (e["total_tax_inr"], e["still_to_pay_inr"], e["advance_tax_applies"]) == (0, -10_000, False)


@pytest.mark.parametrize("dividend,tds,applies", [(1_300_000, 0, True), (1_300_000, 70_000, False), (1_205_000, 0, False)])
def test_advance_tax_starts_at_ten_thousand_after_tds(client, member, dividend, tds, applies):
    _dividend(client, member, dividend)
    if tds:
        _pay(client, member, kind="TDS", amount_inr=tds)
    assert _estimate(client, member)[0]["estimate"]["advance_tax_applies"] is applies


# ── Typed ──

def test_rough_figures_become_taxable_income(client, member):
    assert _enter(client, member, SALARY=2_075_000, RENT=600_000, OTHER=10_000).status_code == 200
    assert _lines(client, member) == {
        "SALARY": (2_075_000, 2_000_000, "TYPED", FY),      # standard deduction
        "RENT": (600_000, 420_000, "TYPED", FY),            # 30% is allowed for repairs
        "OTHER": (10_000, 10_000, "TYPED", FY)}
    _dividend(client, member, 100_000)
    s, _ = _estimate(client, member)
    assert s["total_income_inr"] == 2_530_000
    assert s["estimate"]["total_tax_inr"] == pytest.approx((400_000 * .25 + 130_000 * .30) * 1.04)      # 5,30,000 on top of the salary


def test_a_huf_with_rent(client, huf):
    _enter(client, huf, RENT=600_000)
    _dividend(client, huf, 47_351)
    s, _ = _estimate(client, huf)
    assert s["total_income_inr"] == 467_351
    # Nobody deducts tax on rent for you: it belongs in what is still to pay
    assert s["estimate"]["total_tax_inr"] == pytest.approx(67_351 * .05 * 1.04, abs=0.01)


def test_salary_and_rent_repeat_but_other_income_does_not(client, member):
    _enter(client, member, "2024-25", SALARY=1_000_000, RENT=120_000, OTHER=5_000)
    assert {k: v[3] for k, v in _lines(client, member).items()} == {"SALARY": "2024-25", "RENT": "2024-25"}
    assert _lines(client, member, "2024-25").keys() == {"SALARY", "RENT", "OTHER"}


def test_a_later_year_is_never_used(client, member):
    _enter(client, member, "2026-27", SALARY=1_000_000)
    assert _lines(client, member) == {}


def test_a_zero_says_the_salary_stopped(client, member):
    _enter(client, member, "2024-25", SALARY=1_000_000, RENT=120_000)
    _enter(client, member, SALARY=0, RENT=130_000)
    assert _lines(client, member).keys() == {"RENT"}
    assert _estimate(client, member)[0]["other_income"]["entered"] == {"SALARY": 0, "RENT": 130_000}


def test_clearing_goes_back_to_what_is_known_otherwise(client, member):
    _enter(client, member, SALARY=1_000_000)
    assert _enter(client, member).status_code == 200
    s, _ = _estimate(client, member)
    assert (s["other_income"]["lines"], s["other_income"]["entered"]) == ([], None)


@pytest.mark.parametrize("body,status", [
    ({"other_income": {"SALARY": -1}}, 422), ({"other_income": {"GIFT": 1}}, 422), ({}, 422),
    ({"other_income": {"SALARY": 1}, "total_income_inr": 5}, 422), ({"other_income": {"SALARY": 1}, "member_id": 999}, 404),
])
def test_what_makes_no_sense_is_refused(client, member, body, status):
    assert client.put("/tax/income", json={"member_id": member, "fy": FY, **body}).status_code == status


# ── A total typed before the split existed ──

def test_a_typed_total_leaves_the_rest_as_other_income(client, member):
    _dividend(client, member, 100_000)
    _total(client, member, 4_000_000)
    assert _lines(client, member) == {"UNSPLIT": (3_900_000, 3_900_000, "TYPED", FY)}
    assert _estimate(client, member)[0]["total_income_inr"] == 4_000_000


def test_a_one_off_gain_inside_an_old_total_is_not_carried_over(client, member):
    _sold(client, member, "US", "STOCK_US", "2024-05-01", "2024-06-01", 100_000, 1_100_000)
    _total(client, member, 4_000_000, "2024-25")
    assert _lines(client, member) == {"UNSPLIT": (3_000_000, 3_000_000, "TYPED", "2024-25")}


def test_the_split_replaces_the_total_and_the_other_way_round(client, member):
    _total(client, member, 4_000_000)
    _enter(client, member, SALARY=1_075_000)
    assert _lines(client, member).keys() == {"SALARY"}
    _total(client, member, 4_000_000)
    assert _lines(client, member).keys() == {"UNSPLIT"}


# ── Form 16 ──

def test_a_form_16_takes_the_place_of_the_rough_salary_only(client, member):
    _enter(client, member, SALARY=2_000_000, RENT=100_000)
    _form16(client, member, 1_575_000)
    lines = _lines(client, member)
    assert lines["SALARY"] == (1_575_000, 1_500_000, "FORM16", FY)
    assert lines["RENT"][2] == "TYPED"


def test_two_employers_get_one_standard_deduction(client, member):
    _form16(client, member, 1_000_000, 575_000)
    assert _lines(client, member)["SALARY"][:2] == (1_575_000, 1_500_000)


def test_a_form_16_takes_the_place_of_a_total(client, member):
    _total(client, member, 4_000_000)
    _form16(client, member, 1_575_000)
    assert _lines(client, member).keys() == {"SALARY"}


def test_last_years_form_16_stands_in_until_the_new_one(client, member):
    _form16(client, member, 1_575_000, fy="2025-26")
    assert _lines(client, member, "2026-27")["SALARY"][2:] == ("FORM16", "2025-26")


def test_a_return_without_a_form_16_says_nothing_about_salary(client, member):
    _enter(client, member, SALARY=1_000_000)
    _form16(client, member)
    assert _lines(client, member)["SALARY"][2] == "TYPED"


# ── Crossing the rebate limit ──

def test_a_lost_rebate_is_shown_as_part_of_the_tax(client, member):
    _enter(client, member, SALARY=1_175_000)        # 11,00,000 taxable: no tax on its own
    _dividend(client, member, 500_000)
    s, rows = _estimate(client, member)
    assert s["estimate"]["total_tax_inr"] == pytest.approx(120_000 * 1.04)          # all of the tax on 16,00,000
    assert s["estimate"]["rebate_inr"] == pytest.approx(-50_000 * 1.04)
    assert rows["dividends"]["tax_inr"] == pytest.approx(70_000 * 1.04)
