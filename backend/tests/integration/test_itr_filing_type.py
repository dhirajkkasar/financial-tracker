"""On time, late or revised, under either regime, on either form."""
import json

import pytest

from app.engine.itr.filing import notes
from app.models.itr_return import ItrReturn
from app.schemas.itr_models import FilingIn, ReturnInput
from datetime import date
from tests.factories import ITR_IDENTITY, make_member
from tests.integration.test_itr_generate import _seed_short_term_equity
from tests.prefill_files import PAN, prefill, upload

FIRST = {"receipt_no": "123456789012345", "filed_on": "2026-07-20"}


def _return(client, db, form="ITR1", **patch):
    m = make_member(db, pan=PAN, name="Test Taxpayer")
    if form == "ITR2":
        _seed_short_term_equity(db, m.id)
    rid = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()["id"]
    client.put(f"/itr/returns/{rid}/input", json={**ITR_IDENTITY, "other_income": {"savings_interest": 5000}, **patch})
    return rid


def _status(client, rid, form):
    draft = client.post(f"/itr/returns/{rid}/assemble").json()
    assert draft["form"] == form
    r = client.post(f"/itr/returns/{rid}/generate")
    assert r.status_code == 200, r.text
    body = client.get(f"/itr/returns/{rid}/json").json()["ITR"][form]
    return body["FilingStatus"] if form == "ITR1" else body["PartA_GEN1"]["FilingStatus"]


@pytest.mark.parametrize("form", ["ITR1", "ITR2"])
@pytest.mark.parametrize("filing,regime,code", [
    ({}, "new", 11), ({}, "old", 11), ({"kind": "late"}, "new", 12),
    ({"kind": "revised", **FIRST}, "new", 17), ({"kind": "revised", **FIRST}, "old", 17),
])
def test_the_file_states_how_it_is_filed(client, db, form, filing, regime, code):
    s = _status(client, _return(client, db, form, filing=filing, regime=regime), form)
    assert (s["ReturnFileSec"], s["OptOutNewTaxRegime"]) == (code, "Y" if regime == "old" else "N")
    assert (s.get("ReceiptNo"), s.get("OrigRetFiledDate")) == (
        (FIRST["receipt_no"], FIRST["filed_on"]) if code == 17 else (None, None))


@pytest.mark.parametrize("filing,said", [
    ({"kind": "late"}, "late return cannot use the old regime"),
    ({"kind": "revised", "receipt_no": "123456789012345", "filed_on": "2026-09-01"}, "late return cannot use the old regime"),
    ({"kind": "revised", "filed_on": "2026-07-20"}, "15-digit acknowledgement number"),
    ({"kind": "revised", "receipt_no": "123456789012345"}, "date the first return was filed"),
])
def test_what_stops_the_file(client, db, filing, said):
    rid = _return(client, db, filing=filing, regime="old")
    assert any(said in b for b in client.post(f"/itr/returns/{rid}/assemble").json()["blockers"])
    assert client.post(f"/itr/returns/{rid}/generate").status_code == 422


def test_dates_that_do_not_fit_are_pointed_out():
    def said(day, **filing):
        inp = ReturnInput(member_id=1, fy_label="2025-26", ay_label="2026-27", filing=FilingIn(**filing))
        return " ".join(notes(inp, date(2026, 7, 31), day))
    assert said(date(2026, 7, 1)) == ""
    assert "late" in said(date(2026, 8, 1))
    assert "not passed" in said(date(2026, 7, 1), kind="late")
    assert "31 December" in said(date(2027, 1, 1), kind="late")
    assert "fee" in said(date(2027, 1, 1), kind="revised")


def test_the_prefilled_file_says_a_return_was_already_filed(client, db):
    rid = _return(client, db)
    r = upload(client, rid, prefill(filingStatus={
        "returnFileSec": 17, "receiptNo": FIRST["receipt_no"], "origRetFiledDate": FIRST["filed_on"]}))
    assert any("already filed" in w for w in r.json()["warnings"])
    assert client.get(f"/itr/returns/{rid}").json()["input"]["filing"] == {"kind": "revised", **FIRST}


def _filed(client, rid, member_id, **status):
    """File the generated return, as the department's copy of it."""
    doc = client.get(f"/itr/returns/{rid}/json").json()
    doc["ITR"]["ITR1"]["FilingStatus"].update(status)
    return client.post(f"/itr/filed?member_id={member_id}",
                       files={"file": ("filed.json", json.dumps(doc).encode(), "application/json")})


def test_a_filed_return_is_revised_in_a_copy(client, db):
    rid = _return(client, db)
    assert client.post(f"/itr/returns/{rid}/revise").status_code == 422          # nothing was filed yet
    _status(client, rid, "ITR1")
    member_id = client.get(f"/itr/returns/{rid}").json()["member_id"]
    _filed(client, rid, member_id)
    before = db.get(ItrReturn, rid).output_json

    copy = client.post(f"/itr/returns/{rid}/revise")
    assert copy.status_code == 201, copy.text
    new = copy.json()["id"]
    assert new != rid and copy.json()["revision"] == 1 and copy.json()["status"] == "draft"
    assert client.post(f"/itr/returns/{rid}/revise").json()["id"] == new         # one at a time
    inp = client.get(f"/itr/returns/{new}").json()["input"]
    assert inp["filing"]["kind"] == "revised"
    assert inp["other_income"]["savings_interest"] == 5000
    client.put(f"/itr/returns/{new}/input", json={"filing": FIRST})
    assert _status(client, new, "ITR1")["ReturnFileSec"] == 17
    db.expire_all()
    assert db.get(ItrReturn, rid).status == "filed" and db.get(ItrReturn, rid).output_json == before
    assert client.post("/itr/returns", json={"member_id": member_id, "fy": "2025-26"}).json()["id"] == new

    # the revised return, once filed, closes the copy and leaves the first one
    assert _filed(client, new, member_id).json()["id"] == new
    assert _filed(client, new, member_id).json()["id"] == new
    listed = client.get(f"/itr/returns?member_id={member_id}").json()["returns"]
    assert [(r["id"], r["revision"], r["status"]) for r in listed] == [(rid, 0, "filed"), (new, 1, "filed")]


def test_the_day_of_the_first_return_is_read_from_an_itr_2(client, db):
    rid = _return(client, db, "ITR2")
    _status(client, rid, "ITR2")
    doc = client.get(f"/itr/returns/{rid}/json").json()
    doc["ITR"]["ITR2"]["Verification"]["Date"] = FIRST["filed_on"]
    member_id = client.get(f"/itr/returns/{rid}").json()["member_id"]
    client.post(f"/itr/filed?member_id={member_id}",
                files={"file": ("filed.json", json.dumps(doc).encode(), "application/json")})
    new = client.post(f"/itr/returns/{rid}/revise").json()["id"]
    assert client.get(f"/itr/returns/{new}").json()["input"]["filing"]["filed_on"] == FIRST["filed_on"]


def test_a_changed_regime_is_pointed_out_in_a_revised_return(client, db):
    rid = _return(client, db)
    _status(client, rid, "ITR1")
    _filed(client, rid, client.get(f"/itr/returns/{rid}").json()["member_id"])
    new = client.post(f"/itr/returns/{rid}/revise").json()["id"]
    client.put(f"/itr/returns/{new}/input", json={"filing": FIRST, "regime": "old"})
    draft = client.post(f"/itr/returns/{new}/assemble").json()
    assert draft["blockers"] == [] and any("first return used the new regime" in w for w in draft["warnings"])
