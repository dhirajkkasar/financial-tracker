"""SGB coupons are interest: taxed at slab, never set off against capital losses."""
from datetime import date

from app.models.asset import Asset, AssetClass, AssetType
from app.models.transaction import Transaction, TransactionType
from tests.factories import ITR_IDENTITY, make_member
from tests.prefill_files import upload


def _bond(db, member_id):
    bond = Asset(member_id=member_id, name="SGBTEST", identifier="SGBTEST",
                 asset_type=AssetType.SGB, asset_class=AssetClass.GOLD)
    db.add(bond)
    db.flush()
    for i, (kind, day, units, paise) in enumerate((
        (TransactionType.BUY, date(2021, 6, 1), 10.0, -5_000_000),
        (TransactionType.INTEREST, date(2025, 6, 1), None, 62_500),
        (TransactionType.INTEREST, date(2025, 12, 1), None, 62_500),
    )):
        db.add(Transaction(txn_id=f"sgb-{i}", asset_id=bond.id, type=kind, date=day, units=units, amount_inr=paise))
    db.flush()


def test_tax_summary_counts_the_coupon_as_interest(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _bond(db, m.id)
    s = client.get(f"/tax/summary?fy=2025-26&member_id={m.id}").json()
    assert [(a["asset_name"], a["interest"]) for a in s["interest"]["assets"]] == [("SGBTEST", 1250.0)]
    assert s["stcg"]["assets"] == [] and s["stcg"]["total_gain"] == 0


def test_return_reports_the_coupon_as_other_interest(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _bond(db, m.id)
    rid = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()["id"]
    client.put(f"/itr/returns/{rid}/input", json={
        **ITR_IDENTITY, "other_income": {"savings_interest": 1000, "term_deposit_interest_override": 5000}})
    draft = client.post(f"/itr/returns/{rid}/assemble").json()
    assert draft["buckets"]["other_interest"] == 7250 and draft["buckets"]["stcg_slab"] == 0
    assert client.post(f"/itr/returns/{rid}/generate").status_code == 200
    form = client.get(f"/itr/returns/{rid}/json").json()["ITR"]["ITR1"]["ITR1_IncomeDeductions"]
    rows = form["OthersInc"]["OthersIncDtlsOthSrc"]
    assert {r["OthSrcNatureDesc"]: r["OthSrcOthAmount"] for r in rows} == {"SAV": 1000, "IFD": 5000, "OTH": 1250}


def test_gold_bond_interest_cannot_be_dropped_for_the_departments_figure(client, db):
    m = make_member(db, pan="ABCPE1234F")
    _bond(db, m.id)
    rid = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()["id"]
    upload(client, rid)
    rows = {r["key"]: r for r in client.post(f"/itr/returns/{rid}/assemble").json()["comparison"]}
    assert (rows["other_interest"]["can_take"], rows["dividends"]["can_take"]) == (False, True)
    assert "1,250 of gold bond interest" in rows["other_interest"]["note"]
    url = f"/itr/returns/{rid}/differences/other_interest"
    assert client.post(url, json={"use": "theirs"}).status_code == 422
    assert client.post(url, json={"use": "typed", "amount": 5, "reason": "x"}).status_code == 422
    assert client.post(url, json={"use": "ours"}).status_code == 200
