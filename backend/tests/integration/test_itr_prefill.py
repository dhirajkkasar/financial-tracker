"""The department's pre-filled file: it fills blanks, and every difference is shown."""
import json

import pytest

from app.models.tax_loss_carryforward import LossType, TaxLossCarryForward
from tests.factories import make_member
from tests.prefill_files import BANK_TAN, EMPLOYER_TAN, PAN, prefill, upload


@pytest.fixture
def rid(client, db):
    m = make_member(db, pan=PAN, name="Test Taxpayer")
    return client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()["id"]


def _input(client, rid):
    return client.get(f"/itr/returns/{rid}").json()["input"]


def _assemble(client, rid):
    r = client.post(f"/itr/returns/{rid}/assemble")
    assert r.status_code == 200, r.text
    return r.json()


def _row(draft, key):
    return next((r for r in draft["comparison"] if r["key"] == key), None)


def test_an_empty_return_is_filled_from_it(client, rid):
    r = upload(client, rid)
    assert r.status_code == 200, r.text
    inp = _input(client, rid)
    assert (inp["first_name"], inp["last_name"], inp["dob"]) == ("TEST", "TAXPAYER", "1985-04-12")
    assert (inp["address"]["pin"], inp["address"]["mobile"]) == (560038, "9876543210")
    assert inp["aadhaar"] == ""                                      # the file only has it scrambled
    assert inp["verification"]["father_name"] == "TEST FATHER"
    assert inp["bank_accounts"][0]["is_refund_account"] is True and inp["bank_accounts"][0]["account_type"] == "SBA"
    oi = inp["other_income"]
    assert (oi["savings_interest"], oi["term_deposit_interest_override"], oi["dividends"]) == (15000, 60000, 9000)
    [job] = inp["salary"]
    assert (job["gross_salary"], job["perquisites"], job["profits_in_lieu"], job["tds"]) == (2500000, 480000, 20000, 400000)
    assert (job["employer_tan"], job["employer_city"], job["employer_pin"]) == (EMPLOYER_TAN, "Bengaluru", 560001)
    assert [(t["section"], t["tds"]) for t in inp["tds_credits"]] == [("194A", 6000), ("192A", 2000)]
    assert [(c["bsr_code"], c["serial"], c["amount"]) for c in inp["challans"]] == [("0510308", "1234", 26000)]
    assert inp["deductions"] == {"section_80c": [], "health": inp["deductions"]["health"], "other": {}}     # only offered
    assert inp["prefill"]["deductions"] == {"Section80C": 150000, "Section80CCDEmployer": 100000}


def test_uploading_it_twice_doubles_nothing(client, rid):
    upload(client, rid)
    first = _input(client, rid)
    upload(client, rid)
    assert _input(client, rid) == first


def test_the_basic_pay_that_was_typed_survives_adding_a_file_again(client, rid, monkeypatch):
    upload(client, rid)
    [job] = _input(client, rid)["salary"]
    client.put(f"/itr/returns/{rid}/input", json={"salary": [{**job, "basic_salary": 900000}]})
    upload(client, rid)
    assert _input(client, rid)["salary"][0]["basic_salary"] == 900000

    from app.schemas.itr_models import Form16SummaryIn
    monkeypatch.setattr("app.engine.form16_parser.parse_form16_pdf",
                        lambda _: Form16SummaryIn(employer_tan=EMPLOYER_TAN, gross_salary=2500000))
    r = client.post(f"/itr/returns/{rid}/form16", files={"file": ("f.pdf", b"%PDF", "application/pdf")})
    assert r.status_code == 200, r.text
    [job] = _input(client, rid)["salary"]
    assert (job["source"], job["basic_salary"]) == ("", 900000)


def test_what_was_typed_stays_and_shows_as_a_difference(client, rid):
    client.put(f"/itr/returns/{rid}/input", json={
        "last_name": "TYPED", "other_income": {"savings_interest": 14000},
        "tds_credits": [{"deductor_name": "Bank", "tan": BANK_TAN, "section": "194A", "gross_amount": 50000, "tds": 5000}],
        "challans": [{"bsr_code": "0510308", "date": "2026-06-20", "serial": "01234", "amount": 26000}]})
    upload(client, rid)
    inp = _input(client, rid)
    assert (inp["last_name"], inp["other_income"]["savings_interest"], len(inp["challans"])) == ("TYPED", 14000, 1)
    assert [t["tds"] for t in inp["tds_credits"]] == [5000, 2000]
    draft = _assemble(client, rid)
    row = _row(draft, "savings_interest")
    assert (row["ours"], row["theirs"], row["difference"], row["open"]) == (14000, 15000, -1000, True)
    assert (_row(draft, "tds_others")["ours"], _row(draft, "tds_others")["theirs"]) == (7000, 8000)
    assert _row(draft, "dividends")["open"] is False


def test_another_person_or_year_is_refused(client, rid):
    other = prefill()
    other["personalInfo"]["pan"] = "ABCPX1234F"
    assert "different PAN" in upload(client, rid, other).json()["error"]["message"]
    old = upload(client, rid, prefill(incDeductionsOthIncCPC=[{"itrAy": "2025"}]))
    assert old.status_code == 422 and "2025-26" in old.json()["error"]["message"]
    assert upload(client, rid, {"ITR": {"ITR2": {}}}).status_code == 422
    assert upload(client, rid, []).status_code == 422
    assert _input(client, rid)["prefill"] is None


def test_the_year_is_told_from_the_filing_dates_when_not_stated(client, rid):
    doc = prefill(incDeductionsOthIncCPC=None, filingStatus={"origRetFiledDate": "2025-07-28", "returnFileSec": 17})
    doc["form26as"]["taxPayments"] = None
    assert upload(client, rid, doc).status_code == 422
    doc["filingStatus"] = None
    r = upload(client, rid, doc)
    assert r.status_code == 200 and any("does not say which year" in w for w in r.json()["warnings"])


def test_a_form_16_takes_the_place_of_the_prefilled_salary(client, rid, monkeypatch):
    from app.engine import form16_parser
    from app.schemas.itr_models import Form16SummaryIn

    upload(client, rid)
    monkeypatch.setattr(form16_parser, "parse_form16_pdf", lambda _: Form16SummaryIn(
        employer_name="ACME", employer_tan=EMPLOYER_TAN, period_from="2025-04-01", period_to="2026-03-31",
        gross_salary=2400000, tds=400000))
    client.post(f"/itr/returns/{rid}/form16", files={"file": ("f.pdf", b"x", "application/pdf")})
    inp = _input(client, rid)
    assert [s["gross_salary"] for s in inp["salary"]] == [2400000]
    assert inp["salary"][0]["employer_city"] == "Bengaluru"
    upload(client, rid)
    assert [s["gross_salary"] for s in _input(client, rid)["salary"]] == [2400000]
    assert _row(_assemble(client, rid), "salary")["difference"] == -100000


# ── losses ───────────────────────────────────────────────────────────────────

def _own_loss(db, client, rid, amount):
    member = client.get(f"/itr/returns/{rid}").json()["member_id"]
    db.add(TaxLossCarryForward(member_id=member, fy_label="2022-23", loss_type=LossType.STCL,
                               amount_inr=amount, remaining_inr=amount, expires_fy_label="2030-31"))
    db.flush()


def test_losses_start_from_the_departments_figures(client, db, rid):
    _own_loss(db, client, rid, 500000)
    upload(client, rid)
    draft = _assemble(client, rid)
    row = _row(draft, "stcl")
    assert (row["ours"], row["theirs"], row["used"], row["open"]) == (500000, 300000, 300000, False)
    assert any("losses" in w and "500,000" in w for w in draft["warnings"])
    assert sum(r["amount"] for r in draft["carryforward"]["brought_forward"] if r["loss_type"] == "STCL") == 300000

    client.post(f"/itr/returns/{rid}/differences/stcl", json={"use": "ours", "reason": "As in the filed return"})
    draft = _assemble(client, rid)
    assert (_row(draft, "stcl")["used"], _row(draft, "stcl")["open"]) == (500000, False)
    assert _row(draft, "ltcl")["used"] == 100000


def test_a_file_without_losses_does_not_drop_ours(client, db, rid):
    _own_loss(db, client, rid, 500000)
    upload(client, rid, prefill(scheduleCFL=None))
    row = _row(_assemble(client, rid), "stcl")
    assert (row["used"], row["open"]) == (500000, True)


def test_losses_past_their_eighth_year_are_left_out(client, rid):
    doc = prefill()
    doc["scheduleCFL"]["CarryFwdLossDetail"][0]["AssessmentYear"] = "2017-18"
    upload(client, rid, doc)
    assert _row(_assemble(client, rid), "stcl") is None


# ── settling differences ─────────────────────────────────────────────────────

def test_each_difference_is_settled_by_a_choice(client, rid):
    client.put(f"/itr/returns/{rid}/input", json={
        "other_income": {"savings_interest": 14000, "dividends": 1},
        "tds_credits": [{"deductor_name": "Bank", "tan": BANK_TAN, "section": "194A", "gross_amount": 50000, "tds": 5000}]})
    upload(client, rid)
    settle = lambda key, **body: client.post(f"/itr/returns/{rid}/differences/{key}", json=body)

    _assemble(client, rid)
    assert settle("savings_interest", use="theirs").status_code == 200
    assert _input(client, rid)["other_income"]["savings_interest"] == 15000
    assert settle("dividends", use="typed", amount=8000).status_code == 422                    # needs a reason
    assert settle("dividends", use="typed", amount=8000, reason="One paid twice").status_code == 200
    assert settle("tds_others", use="theirs").status_code == 200
    assert settle("salary", use="typed", amount=5, reason="x").status_code == 422
    assert settle("nonsense", use="ours").status_code == 404
    draft = _assemble(client, rid)
    assert [r["key"] for r in draft["comparison"] if r["open"]] == []
    assert (_row(draft, "dividends")["used"], _row(draft, "dividends")["reason"]) == (8000, "One paid twice")

    # a settled figure that changes later is a new difference
    client.put(f"/itr/returns/{rid}/input", json={"other_income": {"dividends": 7000}})
    assert _row(_assemble(client, rid), "dividends")["open"] is True


def test_open_differences_ask_before_the_file_is_made(client, rid):
    upload(client, rid)
    client.put(f"/itr/returns/{rid}/input", json={"aadhaar": "999999990019", "other_income": {"dividends": 1000}})
    draft = _assemble(client, rid)
    assert draft["blockers"] == []
    r = client.post(f"/itr/returns/{rid}/generate")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "CONFIRMATION_NEEDED")
    assert "ividends" in r.json()["error"]["message"]
    assert client.post(f"/itr/returns/{rid}/generate?confirm=true").status_code == 200
    json.loads(client.get(f"/itr/returns/{rid}/json").content)


def test_nothing_to_compare_without_the_file(client, rid):
    assert _assemble(client, rid)["comparison"] == []
    ready = client.get(f"/itr/returns/{rid}/readiness").json()
    assert any("pre-filled" in s for s in ready["suggestions"])
    assert not any("pre-filled" in s or "filed return" in s for s in ready["missing"])
    upload(client, rid)
    assert client.get(f"/itr/returns/{rid}/readiness").json()["suggestions"] == []


def test_an_huf_is_signed_for_by_its_karta(client, db):
    pan = "ABCHE1234F"
    m = make_member(db, pan=pan, name="Test HUF")
    rid = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()["id"]
    doc = prefill(form24q=None)
    doc["personalInfo"] |= {"pan": pan, "status": "H", "dob": None,
                            "assesseeName": {"surNameOrOrgName": "TEST HUF"},
                            "orgFirmInfo": {"DateOFFormOrIncorp": "2015-04-01"}}
    doc["form26as"]["tdsOnSalaries"] = None
    assert upload(client, rid, doc).status_code == 200
    inp = _input(client, rid)
    assert (inp["dob"], inp["name"], inp["last_name"]) == ("2015-04-01", "Test HUF", "")
    assert (inp["verification"]["name"], inp["verification"]["pan"]) == ("TEST TAXPAYER", PAN)


def test_reported_deductions_that_were_not_used_are_mentioned(client, rid):
    """Only the ones that count under the chosen regime, and not once they are used."""
    def said():
        return [w for w in _assemble(client, rid)["warnings"] if "employer reported" in w]

    upload(client, rid)
    [new] = said()
    assert "80CCD" in new and "80C," not in new and "80C " not in new
    client.put(f"/itr/returns/{rid}/input", json={"regime": "old"})
    [old] = said()
    assert "80C Rs 150,000" in old and "80CCD (employer) Rs 100,000" in old
    client.put(f"/itr/returns/{rid}/input", json={
        "deductions": {"other": {"Section80C": 150000, "Section80CCDEmployer": 100000}}})
    assert said() == []
