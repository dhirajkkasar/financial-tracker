"""A Fidelity vest split across rows with one lot_id keeps every unit, on every page."""
from datetime import date

import pytest

from app.models.asset import Asset, AssetClass, AssetType
from app.models.transaction import Transaction, TransactionType
from tests.factories import make_member


@pytest.fixture
def seeded(db):
    m = make_member(db)
    a = Asset(member_id=m.id, name="ACME", identifier="ACME", currency="USD",
              asset_type=AssetType.STOCK_US, asset_class=AssetClass.EQUITY)
    db.add(a)
    db.flush()
    for i, (type_, day, units, paise) in enumerate([
        (TransactionType.VEST, date(2025, 3, 17), 61.0, -610_000),
        (TransactionType.VEST, date(2025, 3, 17), 36.0, -360_000),
        (TransactionType.VEST, date(2025, 3, 17), 7.0, -70_000),
        (TransactionType.SELL, date(2025, 3, 18), 80.0, 880_000),
    ]):
        db.add(Transaction(txn_id=f"t{i}", asset_id=a.id, type=type_, date=day,
                           units=units, amount_inr=paise, lot_id="vest-1"))
    db.flush()
    return m, a


def test_asset_lots_page(client, seeded):
    _, a = seeded
    body = client.get(f"/assets/{a.id}/returns/lots").json()
    assert sum(m["units_sold"] for m in body["matched_sells"]["items"]) == 80
    assert sum(l["units_remaining"] for l in body["open_lots"]["items"]) == 24


def test_tax_service_open_lots(db, seeded):
    from app.api.dependencies import get_tax_service
    from app.repositories.unit_of_work import UnitOfWork

    _, a = seeded
    with UnitOfWork(db) as uow:
        open_lots, matched = get_tax_service(db)._build_lots_for_asset(a, uow)
    assert sum(l["units"] for l in open_lots) == 24
    assert sum(m["units_sold"] for m in matched) == 80
