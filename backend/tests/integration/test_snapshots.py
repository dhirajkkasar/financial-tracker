"""Today's snapshot holds every member, so the Net Worth chart adds up to the overview."""
from app.models.member import Member
from app.models.snapshot import PortfolioSnapshot


def test_snapshot_is_saved_for_every_member(client, db):
    db.add_all([Member(pan=f"ABCDE123{i}F", name=f"M{i}", is_default=i == 0) for i in range(3)])
    db.commit()
    assert client.post("/snapshots/take").status_code == 200
    db.rollback()             # what was not committed is gone
    assert db.query(PortfolioSnapshot).count() == 3
