"""GET /returns/holdings: every holding with its figures, and the same totals grouped three ways."""
from datetime import date, timedelta

import pytest

from app.repositories.unit_of_work import UnitOfWork
from tests.integration.test_returns_consistency import _asset, _close, _price, _txn, days_ago


@pytest.fixture
def household(client, db):
    """Two people; one open and one closed fund, a closed share, an NPS equity scheme."""
    ids = {n: client.post("/members", json={"pan": p, "name": n}).json()["id"]
           for n, p in (("Asha", "AAAPA0000A"), ("Ravi", "BBBPB1111B"))}
    held = _asset(client, asset_type="MF", asset_class="EQUITY", name="Held", identifier="INF000000001", member_id=ids["Asha"])
    _txn(client, held, "BUY", days_ago(365), 100, -10000.0)
    _txn(client, held, "REDEMPTION", days_ago(10), 20, 2400.0)
    _price(db, held, 120.0)
    closed = _asset(client, asset_type="MF", asset_class="EQUITY", name="Closed", identifier="INF000000002", member_id=ids["Ravi"])
    _txn(client, closed, "BUY", days_ago(365), 100, -10000.0)
    _txn(client, closed, "REDEMPTION", days_ago(5), 100, 9000.0)
    _close(client, closed)
    share = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="ACME", identifier="ACME", member_id=ids["Ravi"])
    _txn(client, share, "BUY", days_ago(365), 10, -1000.0)
    _txn(client, share, "SELL", days_ago(0), 10, 1200.0)
    _close(client, share)
    nps = _asset(client, asset_type="NPS", asset_class="DEBT", name="SBI PENSION FUND SCHEME E - TIER I", identifier="SM001003",
                 member_id=ids["Ravi"])
    _txn(client, nps, "CONTRIBUTION", days_ago(400), 100, -1000.0)
    _price(db, nps, 12.0)
    return {**ids, "held": held, "closed": closed, "share": share, "nps": nps}


def _get(client, query=""):
    resp = client.get(f"/returns/holdings{query}")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _by_id(body):
    return {h["asset_id"]: h for h in body["holdings"]}


def _group(body, by, key):
    return next(g for g in body["groups"][by] if g["key"] == key)


def test_a_holding_says_what_went_in_what_came_out_and_what_it_is_worth(client, household):
    h = _by_id(_get(client))[household["held"]]
    assert (h["put_in"], h["cashed_out"], h["current_value"]) == (10000.0, 2400.0, 9600.0)
    assert h["alltime_pnl"] == pytest.approx(h["cashed_out"] + h["current_value"] - h["put_in"])
    assert h["invested"] == pytest.approx(8000.0)
    assert h["current_pnl"] == pytest.approx(1600.0)
    assert h["is_active"] and h["closed_on"] is None
    assert h["member_id"] == household["Asha"]


def test_a_closed_holding_has_a_closing_date_and_no_value(client, household):
    h = _by_id(_get(client))[household["closed"]]
    assert not h["is_active"]
    assert h["closed_on"] == days_ago(5)
    assert h["current_value"] is None and h["invested"] is None and h["current_pnl"] is None
    assert (h["put_in"], h["cashed_out"], h["alltime_pnl"]) == (10000.0, 9000.0, -1000.0)


def test_type_group_equals_the_breakdown_row_and_counts_closed_holdings(client, household):
    body = _get(client)
    row = next(r for r in client.get("/returns/breakdown").json()["breakdown"] if r["asset_type"] == "MF")
    g = _group(body, "asset_type", "MF")
    assert (g["xirr"], g["alltime_pnl"], g["current_pnl"]) == (row["xirr"], row["alltime_pnl"], row["current_pnl"])
    assert (g["open_count"], g["closed_count"]) == (1, 1)
    assert g["closed"]["alltime_pnl"] == -1000.0
    assert (g["closed"]["put_in"], g["closed"]["cashed_out"]) == (10000.0, 9000.0)
    assert g["closed"]["xirr"] < 0


def test_groups_by_owner_and_class_and_the_total(client, household):
    body = _get(client)
    overview = client.get("/returns/overview").json()
    assert body["total"]["xirr"] == overview["xirr"]
    assert body["total"]["alltime_pnl"] == overview["alltime_pnl"]
    asha = client.get(f"/returns/overview?member_ids={household['Asha']}").json()
    assert _group(body, "member", str(household["Asha"]))["xirr"] == asha["xirr"]
    # an NPS equity scheme holds shares, whatever class it is stored under
    assert {g["key"] for g in body["groups"]["asset_class"]} == {"EQUITY"}


def test_filters_by_type_and_member(client, household):
    body = _get(client, "?types=STOCK_IN")
    assert [h["name"] for h in body["holdings"]] == ["ACME"]
    assert body["total"]["alltime_pnl"] == 200.0
    body = _get(client, f"?member_ids={household['Asha']}")
    assert [h["name"] for h in body["holdings"]] == ["Held"]


def test_a_deposit_has_its_term_and_a_property_the_date_of_its_value(client):
    fd = _asset(client, asset_type="FD", asset_class="DEBT", name="Bank deposit", identifier="FD1")
    client.post(f"/assets/{fd}/fd-detail", json={
        "bank": "B", "fd_type": "FD", "principal_amount": 100000.0, "interest_rate_pct": 7.0,
        "compounding": "QUARTERLY", "start_date": days_ago(100), "maturity_date": days_ago(-20)})
    _txn(client, fd, "CONTRIBUTION", days_ago(100), None, -100000.0)
    home = _asset(client, asset_type="REAL_ESTATE", asset_class="REAL_ESTATE", name="Office", identifier="OFF")
    _txn(client, home, "CONTRIBUTION", days_ago(900), None, -500000.0)
    client.post(f"/assets/{home}/valuations", json={"date": days_ago(300), "value_inr": 600000.0})
    rows = _by_id(_get(client))
    assert (rows[fd]["opened_on"], rows[fd]["matures_on"], rows[fd]["days_to_maturity"]) == (days_ago(100), days_ago(-20), 20)
    assert rows[home]["valued_on"] == days_ago(300)


def test_a_sale_without_its_purchase_is_listed_without_figures(client):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="Orphan", identifier="ORPH")
    _txn(client, a, "SELL", days_ago(30), 10, 2742.0)
    _close(client, a)
    h = _by_id(_get(client))[a]
    assert h["put_in"] is None and h["cashed_out"] is None and h["alltime_pnl"] is None
    assert h["closed_on"] == days_ago(30)
    assert "purchase" in h["message"].lower()


def test_a_holding_without_a_price_is_not_among_the_worst(client):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="No price", identifier="NOPE")
    _txn(client, a, "BUY", days_ago(30), 10, -1000.0)
    assert client.get("/overview/gainers").json()["losers"] == []


def test_recurring_deposits_are_listed_with_the_other_deposits(client):
    for name, kind in (("One", "FD"), ("Two", "RD")):
        a = _asset(client, asset_type=kind, asset_class="DEBT", name=name, identifier=name)
        client.post(f"/assets/{a}/fd-detail", json={
            "bank": "B", "fd_type": kind, "principal_amount": 10000.0, "interest_rate_pct": 7.0,
            "compounding": "QUARTERLY", "start_date": days_ago(100), "maturity_date": days_ago(-300)})
        _txn(client, a, "CONTRIBUTION", days_ago(100), None, -10000.0)
    body = _get(client, "?types=FD,RD")
    assert [(g["key"], g["open_count"]) for g in body["groups"]["asset_type"]] == [("FD", 2)]
    assert {h["asset_type"] for h in body["holdings"]} == {"FD", "RD"}


def test_a_recurring_deposit_says_when_it_matures_and_with_how_much(client):
    a = _asset(client, asset_type="RD", asset_class="DEBT", name="RD", identifier="RD")
    end = date.today() + timedelta(days=20)
    resp = client.post(f"/assets/{a}/fd-detail", json={
        "bank": "B", "fd_type": "RD", "principal_amount": 1000, "interest_rate_pct": 7, "compounding": "QUARTERLY",
        "start_date": str(end.replace(year=end.year - 1, day=min(end.day, 28))), "maturity_date": str(end)})
    assert resp.status_code in (200, 201), resp.text
    row = _get(client, "?types=RD")["holdings"][0]
    assert row["days_to_maturity"] == 20
    assert row["maturity_amount"] > 11_000
