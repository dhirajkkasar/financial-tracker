"""Importing an officially filed return: identity, bank details and losses carry on."""
import json

import pytest

from app.models.tax_loss_carryforward import LossType, TaxLossCarryForward
from app.schemas.itr_models import OtherIncomeIn, ReturnInput
from app.services.itr_assembler import assemble_draft
from app.engine.itr.builders import get_builder
from tests.factories import ITR_IDENTITY, make_member

PAN = "ABCPE1234F"


def _loss_detail(stcl, ltcl, day):
    return {"CarryFwdLossDetail": {"DateOfFiling": day, "TotalHPPTILossCF": 0,
                                   "TotalSTCGPTILossCF": stcl, "TotalLTCGPTILossCF": ltcl}}


def _summary(stcl=0, ltcl=0, hp=0):
    return {"LossSummaryDetail": {"TotalHPPTILossCF": hp, "TotalSTCGPTILossCF": stcl,
                                  "TotalLTCGPTILossCF": ltcl, "OthSrcLossRaceHorseCF": 0}}


CFL = {
    "LossCFFromPrev3rdYearFromAY": _loss_detail(1_000, 300, "2023-06-26"),
    "LossCFFromPrevYrToAY": _loss_detail(500, 0, "2025-07-01"),
    "TotalOfBFLossesEarlierYrs": _summary(1_500, 300),
    "AdjTotBFLossInBFLA": _summary(1_200, 100),
    "CurrentAYloss": _summary(0, 40),
    "TotalLossCFSummary": _summary(300, 240),
}


def _filed(form="ITR-2", pan=PAN, cfl=CFL, ay="2026"):
    inp = ReturnInput(member_id=1, fy_label="2025-26", ay_label="2026-27", pan=pan,
                      first_name="Asha", last_name="Test",
                      other_income=OtherIncomeIn(savings_interest=900_000.0), **ITR_IDENTITY)
    draft = assemble_draft(inp, {"stcg": {"assets": []}, "ltcg": {"assets": []}})
    doc = get_builder(form, "2026-27").build(draft, inp)
    body = doc["ITR"][form.replace("-", "")]
    body["Form_" + form.replace("-", "")]["AssessmentYear"] = ay
    if form == "ITR-2":
        body["ScheduleCFL"] = cfl
    return doc


def _import(client, member, doc):
    raw = doc if isinstance(doc, bytes) else json.dumps(doc).encode()
    return client.post(f"/itr/filed?member_id={member.id}",
                       files={"file": ("filed.json", raw, "application/json")})


def _losses(db, m):
    return {(r.fy_label, r.loss_type.value): (r.remaining_inr, r.date_of_filing, r.expires_fy_label)
            for r in db.query(TaxLossCarryForward).filter_by(member_id=m.id)}


@pytest.mark.parametrize("form", ["ITR-1", "ITR-2"])
def test_next_years_return_starts_with_last_years_details(client, db, form):
    m = make_member(db, pan=PAN)
    r = _import(client, m, _filed(form))
    assert r.status_code == 200, r.text
    assert (r.json()["ay_label"], r.json()["status"]) == ("2026-27", "filed")

    nxt = client.post("/itr/returns", json={"member_id": m.id, "fy": "2026-27"}).json()
    inp = client.get(f"/itr/returns/{nxt['id']}").json()["input"]
    assert (inp["first_name"], inp["last_name"], inp["dob"], inp["aadhaar"]) == (
        "Asha", "Test", "1985-04-12", "999999990019")
    assert inp["address"]["pin"] == 560038
    assert inp["address"]["line2"] == "Indiranagar"
    assert inp["verification"]["father_name"] == "Test Father"
    bank = inp["bank_accounts"][0]
    assert (bank["ifsc"], bank["account_number"], bank["is_refund_account"]) == (
        "TEST0000001", "123456789", True)
    assert inp["other_income"]["savings_interest"] == 0      # income never carries over


def test_an_already_open_return_gets_only_its_blanks_filled(client, db):
    m = make_member(db, pan=PAN)
    nxt = client.post("/itr/returns", json={"member_id": m.id, "fy": "2026-27"}).json()
    client.put(f"/itr/returns/{nxt['id']}/input", json={"address": {"city": "Pune"}})
    _import(client, m, _filed())
    inp = client.get(f"/itr/returns/{nxt['id']}").json()["input"]
    assert (inp["address"]["city"], inp["address"]["line1"], inp["dob"]) == (
        "Pune", "1 Test Road", "1985-04-12")


def test_losses_come_from_the_filed_return_oldest_used_first(client, db):
    m = make_member(db, pan=PAN)
    db.add(TaxLossCarryForward(member_id=m.id, fy_label="2023-24", loss_type=LossType.STCL,
                               amount_inr=9_999.0, remaining_inr=9_999.0, expires_fy_label="2031-32"))
    db.flush()
    for _ in range(2):                                        # idempotent
        assert _import(client, m, _filed()).json()["warnings"] == []
        assert _losses(db, m) == {
            ("2024-25", "STCL"): (300.0, "2025-07-01", "2032-33"),   # 1,200 of 1,500 used
            ("2022-23", "LTCL"): (200.0, "2023-06-26", "2030-31"),
            ("2025-26", "LTCL"): (40.0, None, "2033-34"),
        }


def test_the_tax_page_does_not_overwrite_filed_losses(client, db):
    from datetime import date
    from app.models.asset import AssetType
    from app.models.transaction import TransactionType as T
    from tests.integration.test_itr_losses_and_foreign_assets import _asset

    m = make_member(db, pan=PAN)
    _asset(db, m, AssetType.STOCK_IN, [(T.BUY, "2022-05-01", 10, -90_000), (T.SELL, "2022-08-01", 10, 10_000),
                                       (T.BUY, "2023-05-01", 10, -50_000), (T.SELL, "2023-08-01", 10, 10_000)])
    _import(client, m, _filed())
    before = _losses(db, m)
    for fy in ("2024-25", "2025-26"):
        assert client.get(f"/tax/summary?fy={fy}&member_id={m.id}").status_code == 200
    assert _losses(db, m) == before


def test_an_older_filed_return_does_not_replace_newer_losses(client, db):
    m = make_member(db, pan=PAN)
    _import(client, m, _filed())
    before = _losses(db, m)
    assert _import(client, m, _filed(ay="2025")).status_code == 200
    assert _losses(db, m) == before


def test_a_filed_return_cannot_be_edited_or_regenerated(client, db):
    m = make_member(db, pan=PAN)
    rid = _import(client, m, _filed()).json()["id"]
    assert client.put(f"/itr/returns/{rid}/input", json={"dob": "2000-01-01"}).status_code == 422
    assert client.post(f"/itr/returns/{rid}/assemble").status_code == 422
    assert client.post(f"/itr/returns/{rid}/generate").status_code == 422
    assert "ITR2" in client.get(f"/itr/returns/{rid}/json").json()["ITR"]


@pytest.mark.parametrize("doc, hint", [
    (b"not json", "JSON"),
    ({"hello": 1}, "ITR"),
    ({"ITR": {"ITR3": {}}}, "ITR-1"),
    ({"ITR": {"ITR2": {}}}, "read"),
])
def test_unusable_files_are_refused(client, db, doc, hint):
    r = _import(client, make_member(db, pan=PAN), doc)
    assert r.status_code == 422
    assert hint in r.json()["error"]["message"]


def test_another_persons_return_is_refused_without_echoing_their_pan(client, db):
    m = make_member(db, pan="ZZZPZ9999Z")
    r = _import(client, m, _filed())
    assert r.status_code == 422
    assert "PAN" in r.json()["error"]["message"] and PAN not in r.text


def test_losses_the_app_cannot_carry_are_flagged(client, db):
    m = make_member(db, pan=PAN)
    w = _import(client, m, _filed(cfl={**CFL, "TotalLossCFSummary": _summary(300, 240, hp=700)})).json()["warnings"]
    assert any("house property" in x for x in w)
    w = _import(client, m, _filed(cfl={**CFL, "TotalLossCFSummary": _summary(1, 240)})).json()["warnings"]
    assert any("do not add up" in x for x in w)
