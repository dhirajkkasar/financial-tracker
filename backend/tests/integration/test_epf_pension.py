"""The pension share (EPS) buys a pension, not a balance: it is in no total, only named beside the EPF."""
import pytest

from tests.factories import make_member


@pytest.fixture
def epf(client, db):
    member = make_member(db, pan="ABCDE1234F", name="Asha").id
    db.commit()
    asset = client.post("/assets", json={"name": "EPF", "identifier": "E1", "asset_type": "EPF", "asset_class": "DEBT",
                                         "currency": "INR", "member_id": member}).json()["id"]
    for notes, amount in (("Employee Share", 10_000), ("Employer Share", 8_000), ("Pension Contribution (EPS)", 2_000)):
        r = client.post(f"/assets/{asset}/transactions", json={"type": "CONTRIBUTION", "date": "2025-04-30", "amount_inr": amount, "notes": notes})
        assert r.status_code < 300, r.text
    return asset


def test_pension_is_outside_returns_and_net_worth(client, epf):
    assert client.get("/returns/overview").json()["total_current_value"] == 18_000
    row = next(b for b in client.get("/returns/breakdown").json()["breakdown"] if b["asset_type"] == "EPF")
    assert (row["total_invested"], row["total_current_value"], row["alltime_pnl"]) == (18_000, 18_000, 0)
    assert client.get("/overview/allocation").json()["total_value"] == 18_000


def test_pension_is_outside_goals_and_snapshots(client, epf, db):
    from app.services.snapshot_service import SnapshotService
    goal = client.post("/goals", json={"name": "House", "target_amount_inr": 100_000, "target_date": "2035-01-01"}).json()["id"]
    r = client.post(f"/goals/{goal}/allocations", json={"asset_id": epf, "allocation_pct": 100})
    assert r.status_code < 300, r.text
    assert client.get(f"/goals/{goal}").json()["current_value_inr"] == 18_000
    SnapshotService(db).take_snapshot()
    assert client.get("/snapshots").json()[-1]["total_value_inr"] == 18_000


def test_pension_is_named_in_the_assets_returns(client, epf):
    assert client.get(f"/assets/{epf}/returns").json()["pension_contributed"] == 2_000
    assert client.get(f"/returns/bulk?asset_ids={epf}").json()["returns"][0]["pension_contributed"] == 2_000
