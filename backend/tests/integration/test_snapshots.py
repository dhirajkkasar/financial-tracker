"""Today's snapshot holds every member, so the Net Worth chart adds up to the overview."""
from app.models.member import Member
from app.models.snapshot import PortfolioSnapshot


def test_snapshot_is_saved_for_every_member(client, db):
    db.add_all([Member(pan=f"ABCDE123{i}F", name=f"M{i}", is_default=i == 0) for i in range(3)])
    db.commit()
    assert client.post("/snapshots/take").status_code == 200
    db.rollback()             # what was not committed is gone
    assert db.query(PortfolioSnapshot).count() == 3


def test_history_shows_the_money_put_in_once_every_old_holding_was_entered(client, db):
    from datetime import datetime, timedelta
    from app.models import Asset, PortfolioSnapshot
    from tests.integration.test_returns_consistency import TODAY, _asset, _price, _txn, days_ago

    a = _asset(client, asset_type="MF", asset_class="EQUITY", name="Old fund", identifier="INF000000001")
    _txn(client, a, "BUY", days_ago(900), 100, -10000.0)
    _txn(client, a, "BUY", days_ago(20), 10, -1500.0)
    _price(db, a, 150.0)
    db.query(Asset).update({"created_at": datetime.utcnow() - timedelta(days=60)})
    for days, value in ((90, 100), (50, 1400000), (0, 1650000)):
        db.add(PortfolioSnapshot(date=TODAY - timedelta(days=days), total_value_paise=value, breakdown_json="{}"))
    db.commit()
    rows = client.get("/snapshots").json()
    assert [r["net_put_in_inr"] for r in rows] == [None, 10000.0, 11500.0]
