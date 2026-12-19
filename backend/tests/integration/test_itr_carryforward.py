"""Carry-forward write-back: per-AY, idempotent, driven by the generated draft."""
from datetime import date

from app.models.asset import Asset, AssetClass, AssetType
from app.models.tax_loss_carryforward import LossType, TaxLossCarryForward
from app.models.transaction import Transaction, TransactionType
from tests.factories import ITR_IDENTITY, make_member


def _seed_equity(db, member_id: int, buy_rupees: float, sell_rupees: float) -> None:
    """Buy 2025-01-01, sell 2025-06-01 — 100 units; a loss when sell < buy."""
    asset = Asset(
        member_id=member_id, name="Reliance", identifier="INE002A01018",
        asset_type=AssetType.STOCK_IN, asset_class=AssetClass.EQUITY,
    )
    db.add(asset)
    db.flush()
    db.add(Transaction(
        txn_id="buy", asset_id=asset.id, type=TransactionType.BUY,
        date=date(2025, 1, 1), units=100.0, price_per_unit=buy_rupees,
        amount_inr=int(-buy_rupees * 100 * 100),
    ))
    db.add(Transaction(
        txn_id="sell", asset_id=asset.id, type=TransactionType.SELL,
        date=date(2025, 6, 1), units=100.0, price_per_unit=sell_rupees,
        amount_inr=int(sell_rupees * 100 * 100),
    ))
    db.flush()


def _run(client, db, buy_rupees: float, sell_rupees: float):
    m = make_member(db, pan="ABCPE1234F", name="Test Taxpayer")
    _seed_equity(db, m.id, buy_rupees, sell_rupees)
    r = client.post("/itr/returns", json={"member_id": m.id, "fy": "2025-26"}).json()
    client.put(f"/itr/returns/{r['id']}/input", json=ITR_IDENTITY)
    assert client.post(f"/itr/returns/{r['id']}/assemble").status_code == 200
    return m, r


def _rows(db, member_id: int):
    return (
        db.query(TaxLossCarryForward)
        .filter(TaxLossCarryForward.member_id == member_id)
        .all()
    )


def test_generate_writes_back_the_current_year_loss(client, db):
    m, r = _run(client, db, buy_rupees=600.0, sell_rupees=500.0)   # Rs 10,000 loss
    assert client.post(f"/itr/returns/{r['id']}/generate").status_code == 200

    rows = _rows(db, m.id)
    assert len(rows) == 1
    row = rows[0]
    assert row.loss_type == LossType.STCL
    assert row.fy_label == "2025-26"
    assert row.amount_inr == 10_000.0
    assert row.remaining_inr == 10_000.0
    assert row.date_of_filing == date.today().isoformat()
    assert row.expires_fy_label == "2033-34"


def test_regenerating_does_not_double_the_loss(client, db):
    m, r = _run(client, db, buy_rupees=600.0, sell_rupees=500.0)
    client.post(f"/itr/returns/{r['id']}/generate")
    client.post(f"/itr/returns/{r['id']}/generate")

    rows = _rows(db, m.id)
    assert len(rows) == 1
    assert rows[0].amount_inr == 10_000.0


def test_reassembling_does_not_double_the_loss(client, db):
    """The tax summary also records carry-forwards; it must be idempotent too."""
    m, r = _run(client, db, buy_rupees=600.0, sell_rupees=500.0)
    client.post(f"/itr/returns/{r['id']}/assemble")
    assert _rows(db, m.id)[0].amount_inr == 10_000.0


def test_write_back_clears_a_stale_row_when_the_year_has_no_loss(client, db):
    m, r = _run(client, db, buy_rupees=500.0, sell_rupees=600.0)   # Rs 10,000 gain
    db.add(TaxLossCarryForward(
        member_id=m.id, fy_label="2025-26", loss_type=LossType.STCL,
        amount_inr=99_000.0, remaining_inr=99_000.0, expires_fy_label="2033-34",
    ))
    db.flush()

    assert client.post(f"/itr/returns/{r['id']}/generate").status_code == 200
    assert _rows(db, m.id) == []
