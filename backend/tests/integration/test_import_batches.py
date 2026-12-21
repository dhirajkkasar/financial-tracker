"""Every import is recorded, and undoing it puts the stored data back exactly as it was."""
import json
from datetime import date

import pytest
from sqlalchemy import text

from app.importers.cas_importer import CASImporter
from app.repositories.unit_of_work import UnitOfWork
from app.services.corp_actions_service import NSECorpActionFetcher
from tests.cas_text import fund, statement
from tests.factories import make_member

R1 = "10-Jan-2024 Purchase 1,000.00 100.000 10.0000 100.000"
R2 = "10-Feb-2024 Purchase 1,000.00 100.000 10.0000 200.000"
SPLIT = ["19-Jun-2024 Switch Out Face value changed from Rs.1000.00 to Rs.100.00(To A (2,000.00) (200.000) 10.0000 0.000",
         "20-Jun-2024 Switch In Face value changed from Rs.1000.00 to Rs.100.00(From A 2,000.00 2,000.000 1.0000 2,000.000"]
TABLES = ("assets", "transactions", "valuations", "cas_snapshots", "fd_details")
LOTS = "Date acquired,Quantity,Cost basis,Cost basis/share,Value,Gain/loss,Sale availability date,Transfer availability date,Grant date,Share source,Holding period\n"


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(CASImporter, "_extract_text", lambda self, b: b.decode())
    monkeypatch.setattr(NSECorpActionFetcher, "__init__", lambda self: None)
    monkeypatch.setattr(NSECorpActionFetcher, "fetch", lambda self, *a: [])


@pytest.fixture
def asha(db):
    m = make_member(db); db.commit()
    return m.id


def contents(db):
    """Every stored holding row, as the database holds it."""
    db.expire_all()
    return {t: [tuple(r) for r in db.execute(text(f"select * from {t} order by id"))] for t in TABLES}


def upload(client, source, body, fmt="csv", member=None, inputs=None, name="file"):
    p = client.post(f"/import/preview-file?source={source}&format={fmt}" + (f"&member_id={member}" if member else ""),
                    files={"file": (name, body.encode())}, data={"user_inputs": json.dumps(inputs)} if inputs else None)
    assert p.status_code == 200, p.text
    r = client.post(f"/import/commit-file/{p.json()['preview_id']}?accept_risks=true")
    assert r.status_code == 200 and r.json()["errors"] == [], r.text
    return r.json()


def cas(client, member, rows, **kw):
    return upload(client, "cas", statement(fund(rows, **kw)), "pdf", member, name="cas.pdf")


def undo(client, batch_id):
    return client.post(f"/import/batches/{batch_id}/undo")


def trades(*rows):
    head = "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time\n"
    return head + "\n".join(f"{s},{i},{d},NSE,EQ,EQ,{k},false,{q},{p},{n},1,{d}T10:00:00" for s, i, d, k, q, p, n in rows)


T1 = ("ACME", "INE000A01011", "2024-01-10", "buy", 10, 100, "t1")
T2 = ("ACME", "INE000A01011", "2024-02-10", "buy", 5, 120, "t2")


def test_import_is_listed_with_what_it_did(client, asha):
    made = cas(client, asha, [R1, R2], closing="200.000")
    [batch] = client.get("/import/batches").json()
    assert batch["id"] == made["batch_id"]
    assert (batch["source"], batch["filename"], batch["member_id"]) == ("cas", "cas.pdf", asha)
    assert (batch["period_start"], batch["period_end"]) == ("2024-01-10", "2024-02-10")
    assert (batch["inserted"], batch["skipped"], batch["pruned"]) == (2, 0, 0)
    assert batch["undone_at"] is None and batch["created_at"]


def test_newest_first_and_an_unchanged_file_is_recorded_with_nothing_to_undo(client, asha):
    first = cas(client, asha, [R1], closing="100.000")
    again = cas(client, asha, [R1], closing="100.000")
    listed = client.get("/import/batches").json()
    assert [b["id"] for b in listed] == [again["batch_id"], first["batch_id"]]
    assert (listed[0]["inserted"], listed[0]["skipped"], listed[0]["changes"]) == (0, 1, 0)
    assert listed[0]["period_start"] == "2024-01-10"
    r = undo(client, again["batch_id"])
    assert r.status_code == 409 and "nothing" in r.text.lower()
    assert undo(client, first["batch_id"]).status_code == 200


def test_undo_removes_everything_the_import_created(client, db, asha):
    before = contents(db)
    batch = cas(client, asha, [R1, R2], closing="200.000")["batch_id"]
    assert contents(db) != before
    r = undo(client, batch)
    assert r.status_code == 200 and r.json()["undone_at"]
    assert contents(db) == before
    assert cas(client, asha, [R1, R2], closing="200.000")["inserted"] == 2


def test_undo_restores_rows_corrected_in_place(client, db, asha):
    with UnitOfWork(db) as uow:
        a = uow.assets.create(name="INF000A01011", identifier="INF000A01011", asset_type="MF", asset_class="EQUITY",
                              currency="INR", is_active=False, member_id=asha)
        uow.transactions.create(txn_id="cas_old", asset_id=a.id, type="BUY", date=date(2024, 1, 10), units=100.0,
                                price_per_unit=None, amount_inr=-100000, charges_inr=0, notes="old")
    before = contents(db)
    batch = cas(client, asha, [R1], closing="100.000")["batch_id"]
    assert contents(db)["transactions"] != before["transactions"]
    assert undo(client, batch).status_code == 200
    assert contents(db) == before


def test_undo_reverses_a_face_value_rescale(client, db, asha):
    cas(client, asha, [R1, R2], closing="200.000")
    before = contents(db)
    batch = cas(client, asha, SPLIT, opening="200.000", closing="2,000.000")["batch_id"]
    assert contents(db)["transactions"][:2] != before["transactions"]
    assert undo(client, batch).status_code == 200
    assert contents(db) == before


def test_undo_brings_back_pruned_fidelity_lots(client, db):
    inputs = {"ticker": "FAKE", "exchange_rates": {"2025-03": 86.5}}
    row = "Mar-10-2025,{q}.0000,{c}.00,127.00,0,0,Mar-10-2025,Mar-10-2025,Oct-01-2024,RS,Short\n"
    upload(client, "fidelity_open", LOTS + row.format(q=40, c=5080), inputs=inputs)
    before = contents(db)
    made = upload(client, "fidelity_open", LOTS + row.format(q=30, c=3810), inputs=inputs)
    assert (made["inserted"], made["pruned"]) == (1, 1)
    assert undo(client, made["batch_id"]).status_code == 200
    assert contents(db) == before


def test_undo_reverses_corporate_actions_applied_by_the_import(client, db, monkeypatch):
    before = contents(db)
    monkeypatch.setattr(NSECorpActionFetcher, "fetch", lambda self, *a: [
        {"exDate": "10-JUN-2024", "subject": "Face Value Split From Rs 10/- To Rs 2/-"},
        {"exDate": "10-JUL-2024", "subject": "Dividend - Rs 2 Per Share"}])
    batch = upload(client, "zerodha", trades(T1))["batch_id"]
    assert len(contents(db)["transactions"]) == 3
    assert undo(client, batch).status_code == 200
    assert contents(db) == before


def ppf(*rows, balance):
    return (",,,,,,,\nMr. Test User,State Bank of India,,,,,,\ntest@example.com,Branch Details,,,,,,\n"
            "Date of Statement               :       25-03-2026,Branch Code                  :         00001,,,,,,\n"
            f'"Clear Balance                     :       {balance}CR",Branch Email                  :         test@example.com,,,,,,\n'
            "Lien                                     :       0.00,Account No                     :        10000000001,,,,,,\n"
            "Account Open Date            :       29/03/2012,IFSC Code                      :       SBIN0000001,,,,,,\n"
            "Date,Details,,,Ref No./Cheque No,Debit,Credit,Balance\n" + "\n".join(rows) + "\n")


P1 = '29/03/2012,CASH DEPOSIT SELF,,,,-,"2,000.00","2,000.00"'
P2 = '09/10/2012,CASH DEPOSIT SELF,,,,-,"10,000.55","12,000.55"'


def test_ppf_closing_balance_is_stored_once_per_statement_and_undone(client, db, asha):
    before = contents(db)
    first = upload(client, "ppf", ppf(P1, balance="12,000.55"), member=asha)["batch_id"]
    after_first = contents(db)
    assert [(v[2], v[3]) for v in after_first["valuations"]] == [("2026-03-25", 1200055)]
    # Same closing balance, one more row: the balance is not stored again.
    second = upload(client, "ppf", ppf(P2, P1, balance="12,000.55"), member=asha)["batch_id"]
    assert contents(db)["valuations"] == after_first["valuations"]
    assert undo(client, second).status_code == 200
    assert contents(db) == after_first
    assert undo(client, first).status_code == 200
    assert contents(db) == before


def test_import_that_fails_part_way_leaves_nothing_behind(client, db, monkeypatch):
    before = contents(db)
    monkeypatch.setattr(NSECorpActionFetcher, "fetch", lambda self, *a: [
        {"exDate": "10-JUN-2024", "subject": "Face Value Split From Rs 10/- To Rs 2/-"}])
    p = client.post("/import/preview-file?source=zerodha&format=csv", files={"file": ("t.csv", trades(T1).encode())})
    monkeypatch.setattr("app.repositories.import_batch_repo.ImportBatchRepository.create",
                        lambda self, *a, **k: (_ for _ in ()).throw(RuntimeError("disk full")))
    with pytest.raises(RuntimeError):
        client.post(f"/import/commit-file/{p.json()['preview_id']}?accept_risks=true")
    assert contents(db) == before


def test_undo_is_refused_while_a_later_import_builds_on_it(client, db):
    first = upload(client, "zerodha", trades(T1))["batch_id"]
    second = upload(client, "zerodha", trades(T1, T2))["batch_id"]
    held = contents(db)
    r = undo(client, first)
    assert r.status_code == 409 and f"#{second}" in r.text
    assert contents(db) == held
    assert undo(client, second).status_code == 200
    assert undo(client, first).status_code == 200
    assert contents(db)["transactions"] == []


def test_later_import_of_another_holding_does_not_block_undo(client, db):
    first = upload(client, "zerodha", trades(T1))["batch_id"]
    upload(client, "zerodha", trades(("OTHER", "INE000B01011", "2024-01-10", "buy", 1, 50, "t9")))
    assert undo(client, first).status_code == 200
    assert [a[2] for a in contents(db)["assets"]] == ["OTHER"]


@pytest.mark.parametrize("edit", ["update", "delete"])
def test_undo_is_refused_after_a_manual_change(client, db, edit):
    batch = upload(client, "zerodha", trades(T1))["batch_id"]
    txn = UnitOfWork(db).transactions.list_all()[0]
    url = f"/assets/{txn.asset_id}/transactions/{txn.id}"
    r = client.put(url, json={"units": 11}) if edit == "update" else client.delete(url)
    assert r.status_code in (200, 204), r.text
    held = contents(db)
    r = undo(client, batch)
    assert r.status_code == 409 and "changed" in r.text
    assert contents(db) == held


def test_undo_is_refused_when_a_new_holding_has_since_been_used(client, db):
    batch = upload(client, "zerodha", trades(T1))["batch_id"]
    asset = UnitOfWork(db).assets.list()[0].id
    r = client.post(f"/assets/{asset}/transactions", json={
        "type": "BUY", "date": "2024-03-01", "units": 1, "price_per_unit": 100, "amount_inr": -100, "charges_inr": 0})
    assert r.status_code == 201, r.text
    held = contents(db)
    assert undo(client, batch).status_code == 409
    assert contents(db) == held


def test_price_fetched_for_a_new_holding_does_not_block_undo(client, db):
    batch = upload(client, "zerodha", trades(T1))["batch_id"]
    asset = UnitOfWork(db).assets.list()[0].id
    db.execute(text("insert into price_cache (asset_id, price_inr, fetched_at, is_stale) "
                    f"values ({asset}, 100, '2026-01-01 00:00:00', 0)")); db.commit()
    assert undo(client, batch).status_code == 200
    assert contents(db)["assets"] == []


def test_undo_twice_and_unknown_batches_are_refused(client):
    batch = upload(client, "zerodha", trades(T1))["batch_id"]
    assert undo(client, batch).status_code == 200
    assert undo(client, batch).status_code == 409
    assert undo(client, 999).status_code == 404


def test_list_can_be_limited_to_a_member(client, db, asha):
    ravi = make_member(db, pan="PQRSX6789Z", name="Ravi"); db.commit()
    ravi_id = ravi.id
    upload(client, "zerodha", trades(T1), member=asha)
    upload(client, "zerodha", trades(T2), member=ravi_id)
    assert [b["member_id"] for b in client.get(f"/import/batches?member_ids={ravi_id}").json()] == [ravi_id]
