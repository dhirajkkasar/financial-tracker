"""Targets per asset class for the household, and how far the holdings are from them."""
import pytest

from tests.integration.test_returns_consistency import _asset, _price, _txn, days_ago


def _worth(client, db, amount, member=None, **kw):
    a = _asset(client, member_id=member, **kw)
    _txn(client, a, "BUY", days_ago(400), 1, -float(amount))
    if kw["asset_type"] == "REAL_ESTATE":
        client.post(f"/assets/{a}/valuations", json={"date": days_ago(1), "value_inr": float(amount)})
    else:
        _price(db, a, float(amount))


@pytest.fixture
def holdings(client, db):
    asha = client.post("/members", json={"pan": "AAAPA0000A", "name": "Asha"}).json()["id"]
    ravi = client.post("/members", json={"pan": "BBBPB1111B", "name": "Ravi"}).json()["id"]
    _worth(client, db, 50000, asha, asset_type="MF", asset_class="EQUITY", name="Index", identifier="INF000000001")
    _worth(client, db, 40000, ravi, asset_type="MF", asset_class="DEBT", name="Liquid", identifier="INF000000002")
    _worth(client, db, 10000, ravi, asset_type="GOLD", asset_class="GOLD", name="Gold", identifier="G")
    _worth(client, db, 100000, ravi, asset_type="REAL_ESTATE", asset_class="REAL_ESTATE", name="Office", identifier="O")
    return asha, ravi


def _classes(client, query=""):
    body = client.get(f"/overview/allocation{query}").json()
    return body["plan"], {c["asset_class"]: c for c in body["plan"]["classes"]}


def _save(client, **kw):
    return client.put("/overview/allocation/targets", json={"targets": {}, "band": 5, **kw})


def test_real_estate_is_outside_the_shares(client, holdings):
    plan, c = _classes(client)
    assert set(c) == {"EQUITY", "DEBT", "GOLD"}
    assert (c["EQUITY"]["pct"], c["DEBT"]["pct"], c["GOLD"]["pct"]) == (50.0, 40.0, 10.0)
    assert (plan["real_estate"]["value_inr"], plan["real_estate"]["pct_of_total"]) == (100000.0, 50.0)
    assert plan["targets_apply"] and c["EQUITY"]["target_pct"] is None


def test_a_class_below_its_target_says_what_brings_it_back(client, holdings):
    assert _save(client, targets={"EQUITY": 65}).status_code == 200
    plan, c = _classes(client)
    e = c["EQUITY"]
    assert (e["target_pct"], e["drift_pts"], e["outside_range"]) == (65, -15.0, True)
    assert e["move_inr"] == pytest.approx(15000)                    # 65,000 of 1,00,000
    assert e["new_money_inr"] == pytest.approx(15000 / 0.35)        # (50,000 + x) / (1,00,000 + x) = 65%
    assert c["DEBT"]["target_pct"] is None and not c["DEBT"]["outside_range"]
    assert plan["band"] == 5


def test_a_class_above_its_target_needs_money_in_the_others(client, holdings):
    _save(client, targets={"EQUITY": 40}, band=5)
    e = _classes(client)[1]["EQUITY"]
    assert e["move_inr"] == pytest.approx(-10000)
    assert e["new_money_inr"] == pytest.approx(25000)               # 50,000 is 40% of 1,25,000


def test_inside_the_range_nothing_is_asked(client, holdings):
    _save(client, targets={"EQUITY": 54}, band=5)
    e = _classes(client)[1]["EQUITY"]
    assert not e["outside_range"]


def test_targets_are_for_the_whole_household(client, holdings):
    _save(client, targets={"EQUITY": 65})
    asha, ravi = holdings
    plan, c = _classes(client, f"?member_ids={asha}")
    assert not plan["targets_apply"] and c["EQUITY"]["target_pct"] is None
    assert _classes(client, f"?member_ids={asha},{ravi}")[0]["targets_apply"]


@pytest.mark.parametrize("body,words", [
    ({"targets": {"EQUITY": 101}}, "between 0 and 100"),
    ({"targets": {"EQUITY": 65, "DEBT": 40}}, "105%"),
    ({"targets": {"EQUITY": 65, "DEBT": 20, "GOLD": 5}}, "90%"),
    ({"targets": {"EQUITY": 65}, "band": 0}, "1 to 20"),
    ({"targets": {"REAL_ESTATE": 10}}, "REAL_ESTATE"),
])
def test_targets_that_cannot_work_are_refused(client, body, words):
    resp = _save(client, **body)
    assert resp.status_code == 422
    assert words in resp.json()["error"]["message"]


def test_a_target_can_be_cleared(client, holdings):
    _save(client, targets={"EQUITY": 65, "DEBT": 30})
    _save(client, targets={"DEBT": 30}, band=7)
    plan, c = _classes(client)
    assert (c["EQUITY"]["target_pct"], c["DEBT"]["target_pct"], plan["band"]) == (None, 30, 7)


def test_no_holdings_is_not_an_error(client):
    _save(client, targets={"EQUITY": 65})
    assert client.get("/overview/allocation").json()["plan"]["classes"] == []


def test_nps_equity_scheme_counts_as_equity_and_the_others_as_debt(client, db):
    _worth(client, db, 30000, asset_type="NPS", asset_class="DEBT", name="SBI PENSION FUND SCHEME E - TIER I", identifier="SM001003")
    _worth(client, db, 10000, asset_type="NPS", asset_class="DEBT", name="SBI PENSION FUND SCHEME G - TIER I", identifier="SM001005")
    c = _classes(client)[1]
    assert (c["EQUITY"]["value_inr"], c["DEBT"]["value_inr"]) == (30000.0, 10000.0)
    assert {a["asset_class"]: a["value_inr"] for a in client.get("/overview/allocation").json()["allocations"]} == {
        "EQUITY": 30000.0, "DEBT": 10000.0}
