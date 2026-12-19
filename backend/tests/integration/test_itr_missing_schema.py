"""A return for an AY whose official schema is not bundled must fail cleanly."""
from datetime import date

from app.models.asset import Asset, AssetClass, AssetType
from app.models.transaction import Transaction, TransactionType
from tests.factories import ITR_IDENTITY, make_member


def _seed_stcg_2024(db, member_id: int) -> None:
    """Buy 2024-05-01, sell 2024-11-01 -> STCG u/s 111A in FY 2024-25 -> ITR-2."""
    asset = Asset(
        member_id=member_id, name="Reliance", identifier="INE002A01018",
        asset_type=AssetType.STOCK_IN, asset_class=AssetClass.EQUITY,
    )
    db.add(asset)
    db.flush()
    db.add(Transaction(
        txn_id="buy", asset_id=asset.id, type=TransactionType.BUY,
        date=date(2024, 5, 1), units=100.0, price_per_unit=500.0,
        amount_inr=-5_000_000,
    ))
    db.add(Transaction(
        txn_id="sell", asset_id=asset.id, type=TransactionType.SELL,
        date=date(2024, 11, 1), units=100.0, price_per_unit=600.0,
        amount_inr=6_000_000,
    ))
    db.flush()


def test_generate_ay2025_without_bundled_schema_is_422(client, db):
    m = make_member(db, pan="ABCPE1234F", name="Test Taxpayer")
    _seed_stcg_2024(db, m.id)
    r = client.post("/itr/returns", json={"member_id": m.id, "fy": "2024-25"}).json()
    client.put(f"/itr/returns/{r['id']}/input", json=ITR_IDENTITY)
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200

    resp = client.post(f"/itr/returns/{r['id']}/generate")
    assert resp.status_code == 422
    message = resp.json()["error"]["message"]
    assert "schema" in message.lower()
    assert "2025-26" in message
