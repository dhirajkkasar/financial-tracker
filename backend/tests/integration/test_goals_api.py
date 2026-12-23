import pytest
from tests.factories import make_asset


def make_goal(**overrides):
    return {
        "name": "Retirement",
        "target_amount_inr": 5000000.0,
        "target_date": "2040-01-01",
        "assumed_return_pct": 12.0,
        **overrides,
    }


def test_create_goal(client):
    resp = client.post("/goals", json=make_goal())
    assert resp.status_code == 201
    data = resp.json()
    assert data["name"] == "Retirement"
    assert data["target_amount_inr"] == 5000000.0


def test_add_allocation_valid(client):
    goal_resp = client.post("/goals", json=make_goal())
    goal_id = goal_resp.json()["id"]
    asset1_resp = client.post("/assets", json=make_asset(name="Asset1"))
    asset1_id = asset1_resp.json()["id"]
    asset2_resp = client.post("/assets", json=make_asset(name="Asset2", identifier="HDFC"))
    asset2_id = asset2_resp.json()["id"]

    resp1 = client.post(f"/goals/{goal_id}/allocations", json={"asset_id": asset1_id, "allocation_pct": 70})
    assert resp1.status_code == 201

    resp2 = client.post(f"/goals/{goal_id}/allocations", json={"asset_id": asset2_id, "allocation_pct": 30})
    assert resp2.status_code == 201


def test_add_allocation_invalid_sum_returns_422(client):
    goal1_resp = client.post("/goals", json=make_goal(name="Goal1"))
    goal1_id = goal1_resp.json()["id"]
    goal2_resp = client.post("/goals", json=make_goal(name="Goal2"))
    goal2_id = goal2_resp.json()["id"]
    asset_resp = client.post("/assets", json=make_asset())
    asset_id = asset_resp.json()["id"]

    # Allocate 70% for goal1
    resp1 = client.post(f"/goals/{goal1_id}/allocations", json={"asset_id": asset_id, "allocation_pct": 70})
    assert resp1.status_code == 201

    # Try to allocate 40% for goal2 → total would be 110% → 422
    resp2 = client.post(f"/goals/{goal2_id}/allocations", json={"asset_id": asset_id, "allocation_pct": 40})
    assert resp2.status_code == 422
    assert resp2.json()["error"]["code"] == "VALIDATION_ERROR"


def test_add_allocation_not_multiple_of_10_returns_422(client):
    goal_resp = client.post("/goals", json=make_goal())
    goal_id = goal_resp.json()["id"]
    asset_resp = client.post("/assets", json=make_asset())
    asset_id = asset_resp.json()["id"]

    resp = client.post(f"/goals/{goal_id}/allocations", json={"asset_id": asset_id, "allocation_pct": 75})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"


def test_add_allocation_unallocated_asset_valid(client):
    # Asset with 0 allocations is valid (no constraint needed)
    asset_resp = client.post("/assets", json=make_asset())
    assert asset_resp.status_code == 201
    # Just check we can create and list goals without errors
    goal_resp = client.post("/goals", json=make_goal())
    assert goal_resp.status_code == 201


def test_update_allocation_revalidates_sum(client):
    goal1_resp = client.post("/goals", json=make_goal(name="Goal1"))
    goal1_id = goal1_resp.json()["id"]
    goal2_resp = client.post("/goals", json=make_goal(name="Goal2"))
    goal2_id = goal2_resp.json()["id"]
    asset_resp = client.post("/assets", json=make_asset())
    asset_id = asset_resp.json()["id"]

    # Allocate 70% to goal1, 30% to goal2 → sum = 100%
    alloc1_resp = client.post(f"/goals/{goal1_id}/allocations", json={"asset_id": asset_id, "allocation_pct": 70})
    alloc1_id = alloc1_resp.json()["id"]
    client.post(f"/goals/{goal2_id}/allocations", json={"asset_id": asset_id, "allocation_pct": 30})

    # Update goal1 to 80% → sum would be 80+30=110% → 422
    resp = client.put(f"/goals/{goal1_id}/allocations/{alloc1_id}", json={"allocation_pct": 80})
    assert resp.status_code == 422
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"

    # Update goal1 to 60% → sum would be 60+30=90% (not 0 or 100) → 422
    resp2 = client.put(f"/goals/{goal1_id}/allocations/{alloc1_id}", json={"allocation_pct": 60})
    assert resp2.status_code == 422

    # Update goal1 to 70% (same) → sum = 100% → OK
    resp3 = client.put(f"/goals/{goal1_id}/allocations/{alloc1_id}", json={"allocation_pct": 70})
    assert resp3.status_code == 200


def test_delete_allocation_revalidates_sum(client):
    goal_resp = client.post("/goals", json=make_goal())
    goal_id = goal_resp.json()["id"]
    asset1_resp = client.post("/assets", json=make_asset(name="A1"))
    asset1_id = asset1_resp.json()["id"]
    asset2_resp = client.post("/assets", json=make_asset(name="A2", identifier="HDFC"))
    asset2_id = asset2_resp.json()["id"]

    alloc1_resp = client.post(f"/goals/{goal_id}/allocations", json={"asset_id": asset1_id, "allocation_pct": 70})
    alloc1_id = alloc1_resp.json()["id"]
    alloc2_resp = client.post(f"/goals/{goal_id}/allocations", json={"asset_id": asset2_id, "allocation_pct": 30})
    alloc2_id = alloc2_resp.json()["id"]

    # Delete asset2's only allocation → asset2 sum goes to 0 (fully unlinked) → valid
    resp = client.delete(f"/goals/{goal_id}/allocations/{alloc2_id}")
    assert resp.status_code == 204

    # Delete asset1's only allocation → asset1 sum goes to 0 → valid
    resp2 = client.delete(f"/goals/{goal_id}/allocations/{alloc1_id}")
    assert resp2.status_code == 204


def test_list_allocations(client):
    goal_resp = client.post("/goals", json=make_goal())
    goal_id = goal_resp.json()["id"]
    asset_resp = client.post("/assets", json=make_asset())
    asset_id = asset_resp.json()["id"]

    client.post(f"/goals/{goal_id}/allocations", json={"asset_id": asset_id, "allocation_pct": 100})

    resp = client.get(f"/goals/{goal_id}/allocations")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["allocation_pct"] == 100


def test_goal_target_amount_roundtrip(client):
    resp = client.post("/goals", json=make_goal(target_amount_inr=1234567.89))
    assert resp.status_code == 201
    assert resp.json()["target_amount_inr"] == 1234567.89


# ── Monthly amount, growth and projection ────────────────────────────────────

def test_goal_keeps_its_monthly_amount_and_growth(client):
    goal = client.post("/goals", json=make_goal(monthly_contribution_inr=25000.5, assumed_return_pct=9)).json()
    assert (goal["monthly_contribution_inr"], goal["assumed_return_pct"]) == (25000.5, 9)
    goal = client.put(f"/goals/{goal['id']}", json={"monthly_contribution_inr": 0, "assumed_return_pct": 0}).json()
    assert (goal["monthly_contribution_inr"], goal["assumed_return_pct"]) == (0, 0)
    assert goal["projection"] == {"projected_inr": 0.0, "status": "BEHIND", "extra_monthly_inr": goal["projection"]["extra_monthly_inr"]}
    assert goal["projection"]["extra_monthly_inr"] > 0


def test_other_numbers_can_be_tried_without_saving(client):
    goal = client.post("/goals", json=make_goal()).json()
    tried = client.get(f"/goals/{goal['id']}/projection?monthly=100000&return_pct=10").json()
    assert tried["projected_inr"] > goal["projection"]["projected_inr"]
    assert client.get(f"/goals/{goal['id']}").json()["monthly_contribution_inr"] == 0


@pytest.mark.parametrize("bad", [{"monthly_contribution_inr": -1}, {"assumed_return_pct": 31}, {"target_amount_inr": 0}, {"name": "  "}])
def test_goal_figures_that_make_no_sense_are_refused(client, bad):
    assert client.post("/goals", json=make_goal(**bad)).status_code == 422
    goal = client.post("/goals", json=make_goal()).json()
    assert client.put(f"/goals/{goal['id']}", json=bad).status_code == 422


# ── Sharing holdings out in one go ───────────────────────────────────────────

@pytest.fixture
def two_goals(client):
    a, b = (client.post("/goals", json=make_goal(name=n)).json()["id"] for n in ("A", "B"))
    x, y = (client.post("/assets", json=make_asset(name=n, identifier=n)).json()["id"] for n in ("X", "Y"))
    return a, b, x, y


def _shares(client):
    return {(al["asset_id"], g["name"]): al["allocation_pct"] for g in client.get("/goals").json() for al in g["allocations"]}


def _share_out(client, *holdings):
    return client.put("/goals/allocations", json={"holdings": [{"asset_id": i, "shares": s} for i, s in holdings]})


def test_share_out_several_holdings_at_once(client, two_goals):
    a, b, x, y = two_goals
    assert _share_out(client, (x, {a: 40, b: 60}), (y, {a: 100})).status_code == 200
    assert _shares(client) == {(x, "A"): 40, (x, "B"): 60, (y, "A"): 100}
    # only what is sent changes; an empty share takes the holding out of every goal
    assert _share_out(client, (x, {b: 100})).status_code == 200
    assert _shares(client) == {(x, "B"): 100, (y, "A"): 100}
    assert _share_out(client, (y, {})).status_code == 200
    assert _shares(client) == {(x, "B"): 100}


@pytest.mark.parametrize("shares", [{"A": 50}, {"A": 60, "B": 60}, {"A": 55, "B": 45}, {"A": 110, "B": -10}])
def test_one_wrong_holding_changes_none(client, two_goals, shares):
    a, b, x, y = two_goals
    ids = {"A": a, "B": b}
    resp = _share_out(client, (y, {a: 100}), (x, {ids[k]: v for k, v in shares.items()}))
    assert resp.status_code == 422
    assert "X" in resp.json()["error"]["message"]
    assert _shares(client) == {}


def test_share_out_needs_holdings_and_goals_that_exist(client, two_goals):
    a, _, x, _ = two_goals
    assert _share_out(client, (999, {a: 100})).status_code == 404
    assert _share_out(client, (x, {999: 100})).status_code == 404


def test_a_goal_that_shares_a_holding_is_not_deleted_until_the_holding_is_reassigned(client, two_goals):
    a, b, x, _ = two_goals
    _share_out(client, (x, {a: 40, b: 60}))
    resp = client.delete(f"/goals/{a}")
    assert resp.status_code == 422 and "X" in resp.json()["error"]["message"]
    _share_out(client, (x, {a: 100}))
    assert client.delete(f"/goals/{a}").status_code == 204
    assert _shares(client) == {}


def test_a_goal_with_the_only_part_of_a_holding_can_be_deleted(client, two_goals):
    a, _, x, _ = two_goals
    assert client.post(f"/goals/{a}/allocations", json={"asset_id": x, "allocation_pct": 50}).status_code == 201
    assert client.delete(f"/goals/{a}").status_code == 204


def test_a_target_date_centuries_away_is_refused(client, two_goals):
    a, _, x, _ = two_goals
    assert client.put(f"/goals/{a}", json={"target_date": "9999-12-31"}).status_code == 422
    assert client.get("/goals").status_code == 200


# ── closed holdings ────────────────────────────────────────────────────────

@pytest.fixture
def split(client, db):
    """A holding shared by two goals, then closed."""
    from app.models.asset import Asset
    goals = [client.post("/goals", json=make_goal(name=n)).json()["id"] for n in ("One", "Two")]
    asset = client.post("/assets", json=make_asset(name="Old deposit", asset_type="FD", asset_class="DEBT")).json()["id"]
    _share_out(client, (asset, {goals[0]: 50, goals[1]: 50}))

    def set_active(active):
        db.get(Asset, asset).is_active = active
        db.commit()
    return goals, asset, set_active


def test_a_closed_holding_is_in_no_goal_and_comes_back_if_reopened(client, split):
    goals, asset, set_active = split
    assert [a["asset_id"] for a in client.get(f"/goals/{goals[0]}").json()["allocations"]] == [asset]
    set_active(False)
    assert client.get(f"/goals/{goals[0]}").json()["allocations"] == []
    assert client.get(f"/goals/{goals[0]}/allocations").json() == []
    assert client.get(f"/assets/{asset}").json()["goals"] == []
    set_active(True)
    assert [a["allocation_pct"] for a in client.get(f"/goals/{goals[0]}").json()["allocations"]] == [50]


def test_a_closed_holding_does_not_add_to_the_goal(client, split, monkeypatch):
    from app.services.returns.portfolio_returns_service import PortfolioReturnsService
    monkeypatch.setattr(PortfolioReturnsService, "get_asset_returns", lambda self, asset_id: {"current_value": 1000.0})
    goals, _, set_active = split
    assert client.get(f"/goals/{goals[0]}").json()["current_value_inr"] == 500
    set_active(False)
    assert client.get(f"/goals/{goals[0]}").json()["current_value_inr"] == 0


def test_a_closed_holding_cannot_be_given_to_a_goal(client, split):
    goals, asset, set_active = split
    set_active(False)
    shared = _share_out(client, (asset, {goals[0]: 100}))
    assert shared.status_code == 422 and "closed" in shared.json()["error"]["message"]
    assert _share_out(client, (asset, {})).status_code == 200
    added = client.post(f"/goals/{goals[0]}/allocations", json={"asset_id": asset, "allocation_pct": 100})
    assert added.status_code == 422 and "closed" in added.json()["error"]["message"]


def test_a_closed_holding_does_not_hold_up_deleting_a_goal(client, split):
    """Its other shares go too: reopened, it must not be left at 50%."""
    goals, asset, set_active = split
    assert client.delete(f"/goals/{goals[0]}").status_code == 422
    set_active(False)
    assert client.delete(f"/goals/{goals[0]}").status_code == 204
    set_active(True)
    assert client.get(f"/goals/{goals[1]}").json()["allocations"] == []
