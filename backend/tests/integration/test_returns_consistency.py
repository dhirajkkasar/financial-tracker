"""Every page must tell the same story: one XIRR, one all-time P&L.

Money in  = purchases, SIPs, contributions (closed holdings included)
Money out = redemptions, dividends, maturities
P&L       = money out + today's value − money in
"""
from datetime import date, timedelta

import pytest

from app.repositories.unit_of_work import UnitOfWork
from tests.factories import make_asset, make_transaction

TODAY = date.today()


def days_ago(n: int) -> str:
    return (TODAY - timedelta(days=n)).isoformat()


def _asset(client, **kw) -> int:
    resp = client.post("/assets", json=make_asset(**kw))
    assert resp.status_code in (200, 201), resp.text
    return resp.json()["id"]


def _txn(client, asset_id, type_, when, units, amount):
    resp = client.post(f"/assets/{asset_id}/transactions", json=make_transaction(
        type=type_, date=when, units=units, amount_inr=amount,
        price_per_unit=abs(amount) / units if units else None))
    assert resp.status_code in (200, 201), resp.text


def _price(db, asset_id, inr):
    from datetime import datetime
    with UnitOfWork(db) as uow:
        uow.price_cache.upsert(asset_id=asset_id, price_inr=round(inr * 100),
                               source="test", fetched_at=datetime.utcnow(), is_stale=False)


def _close(client, asset_id):
    resp = client.put(f"/assets/{asset_id}", json={"is_active": False})
    assert resp.status_code == 200, resp.text


def _row(client, asset_type):
    return next(r for r in client.get("/returns/breakdown").json()["breakdown"]
                if r["asset_type"] == asset_type)


@pytest.fixture
def held_and_closed_funds(client, db):
    held = _asset(client, asset_type="MF", asset_class="EQUITY", name="Held", identifier="INF000000001")
    _txn(client, held, "BUY", days_ago(365), 100, -10000.0)
    _price(db, held, 120.0)                       # +2,000 unrealised, +20%
    closed = _asset(client, asset_type="MF", asset_class="EQUITY", name="Closed", identifier="INF000000002")
    _txn(client, closed, "BUY", days_ago(365), 100, -10000.0)
    _txn(client, closed, "REDEMPTION", days_ago(0), 100, 10000.0)   # flat
    _close(client, closed)
    return held, closed


def test_xirr_counts_closed_holdings_on_home_and_on_the_type_page(client, held_and_closed_funds):
    # 20,000 in a year ago; 10,000 redeemed + 12,000 held today = +10%
    assert client.get("/returns/overview?types=MF").json()["xirr"] == pytest.approx(0.10, abs=1e-3)
    assert client.get("/returns/overview").json()["xirr"] == pytest.approx(0.10, abs=1e-3)
    assert _row(client, "MF")["xirr"] == pytest.approx(0.10, abs=1e-3)


def test_overview_reports_current_and_alltime_pnl_matching_the_home_row(client, held_and_closed_funds):
    page = client.get("/returns/overview?types=MF").json()
    assert page["current_pnl"] == pytest.approx(2000.0)
    assert page["alltime_pnl"] == pytest.approx(2000.0)
    row = _row(client, "MF")
    assert (row["current_pnl"], row["alltime_pnl"]) == (page["current_pnl"], page["alltime_pnl"])


def test_dividends_are_part_of_alltime_pnl(client, db):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="Payer", identifier="PAYER")
    _txn(client, a, "BUY", days_ago(365), 10, -1000.0)
    _txn(client, a, "DIVIDEND", days_ago(30), 10, 50.0)
    _price(db, a, 110.0)
    r = client.get(f"/assets/{a}/returns").json()
    assert r["alltime_pnl"] == pytest.approx(150.0)
    assert _row(client, "STOCK_IN")["current_pnl"] == pytest.approx(100.0)
    assert _row(client, "STOCK_IN")["alltime_pnl"] == pytest.approx(150.0)


def test_matured_deposit_counts_principal_and_maturity_in_xirr(client):
    a = _asset(client, asset_type="FD", asset_class="DEBT", name="Old FD", identifier="FD1")
    client.post(f"/assets/{a}/fd-detail", json={
        "bank": "B", "fd_type": "FD", "principal_amount": 100000.0, "interest_rate_pct": 8.0,
        "compounding": "YEARLY", "start_date": "2022-01-01", "maturity_date": "2023-01-01"})
    _txn(client, a, "CONTRIBUTION", "2022-01-01", None, -100000.0)
    client.put(f"/assets/{a}/fd-detail", json={"is_matured": True, "maturity_amount": 108000.0})
    _close(client, a)
    page = client.get("/returns/overview?types=FD").json()
    assert page["xirr"] == pytest.approx(0.08, abs=1e-3)
    assert page["alltime_pnl"] == pytest.approx(8000.0)


def test_sale_without_a_purchase_is_left_out_and_explained(client):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="Orphan", identifier="ORPH")
    _txn(client, a, "SELL", "2023-06-01", 10, 2742.0)
    r = client.get(f"/assets/{a}/returns").json()
    assert r["alltime_pnl"] is None
    assert "purchase" in r["message"].lower()
    assert client.get("/returns/overview?types=STOCK_IN").json()["alltime_pnl"] in (None, 0)


def test_nps_fees_reduce_pnl_the_same_way_everywhere(client, db):
    a = _asset(client, asset_type="NPS", asset_class="DEBT", name="Scheme E", identifier="SM1")
    _txn(client, a, "CONTRIBUTION", days_ago(400), 100, -1000.0)
    _txn(client, a, "BILLING", days_ago(200), 1, -10.0)
    _price(db, a, 12.0)                            # 99 units × 12 = 1,188
    page = client.get("/returns/overview?types=NPS").json()
    assert page["current_pnl"] == pytest.approx(188.0)
    assert page["alltime_pnl"] == pytest.approx(188.0)
    assert _row(client, "NPS")["alltime_pnl"] == pytest.approx(188.0)


def test_one_day_trade_has_no_annualised_return(client):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="Intraday", identifier="INTRA")
    _txn(client, a, "BUY", "2021-10-29", 10, -8000.0)
    _txn(client, a, "SELL", "2021-10-29", 10, 7500.0)
    _close(client, a)
    r = client.get(f"/assets/{a}/returns").json()
    assert r["xirr"] is None
    assert r["alltime_pnl"] == pytest.approx(-500.0)


@pytest.mark.parametrize("type_,sent,stored", [
    ("BUY", 5000.0, -5000.0), ("CONTRIBUTION", 5000.0, -5000.0), ("BUY", -5000.0, -5000.0),
    ("SELL", -5000.0, 5000.0), ("DIVIDEND", 50.0, 50.0),
])
def test_manual_entry_stores_the_sign_its_type_implies(client, type_, sent, stored):
    a = _asset(client, asset_type="GOLD", asset_class="GOLD", name="Gold", identifier="G")
    resp = client.post(f"/assets/{a}/transactions", json=make_transaction(
        type=type_, date="2023-03-28", units=10, amount_inr=sent))
    assert resp.json()["amount_inr"] == stored


def test_transaction_date_can_be_corrected(client):
    a = _asset(client, asset_type="GOLD", asset_class="GOLD", name="Bond", identifier=None)
    _txn(client, a, "BUY", "2021-06-25", 15, -75000.0)
    row = client.get(f"/assets/{a}/transactions").json()["items"][0]
    resp = client.put(f"/assets/{a}/transactions/{row['id']}", json={"date": "2021-06-01"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["date"] == "2021-06-01"


def test_closed_fund_shows_what_was_invested_despite_unit_rounding(client):
    """0.1 + 0.2 − 0.3 is not exactly 0: the leftover must not count as an open lot."""
    a = _asset(client, asset_type="MF", asset_class="EQUITY", name="Exited", identifier="INF000000009")
    _txn(client, a, "BUY", days_ago(900), 0.1, -1000.0)
    _txn(client, a, "BUY", days_ago(800), 0.2, -2000.0)
    _txn(client, a, "REDEMPTION", days_ago(10), 0.1 + 0.2 - 1e-9, 3600.0)
    _close(client, a)
    returns = client.get(f"/assets/{a}/returns").json()
    assert returns["total_invested"] == pytest.approx(3000.0)
    assert returns["alltime_pnl"] == pytest.approx(600.0)
    assert client.get(f"/assets/{a}/returns/lots").json()["open_lots"]["total"] == 0


def test_bond_interest_counts_in_pnl_and_xirr(client, db):
    a = _asset(client, asset_type="GOLD", asset_class="GOLD", name="Bond2", identifier=None)
    _txn(client, a, "BUY", days_ago(365), 10, -10000.0)
    _price(db, a, 1000.0)
    _txn(client, a, "INTEREST", days_ago(0), None, 250.0)
    returns = client.get(f"/assets/{a}/returns").json()
    assert returns["alltime_pnl"] == pytest.approx(250.0)
    assert returns["xirr"] == pytest.approx(0.025, abs=1e-3)
    assert _row(client, "GOLD")["alltime_pnl"] == pytest.approx(250.0)


def test_sovereign_gold_bonds_are_reported_as_gold_but_taxed_as_bonds(client, db):
    member = client.post("/members", json={"pan": "ABCDE1234F", "name": "Asha"}).json()["id"]
    coins = _asset(client, asset_type="GOLD", asset_class="GOLD", name="Coins", identifier=None, member_id=member)
    _txn(client, coins, "BUY", days_ago(365), 10, -10000.0)
    _price(db, coins, 1100.0)
    bond = _asset(client, asset_type="SGB", asset_class="GOLD", name="SGBTEST", identifier=None, member_id=member)
    _txn(client, bond, "BUY", days_ago(365), 10, -10000.0)
    _txn(client, bond, "INTEREST", days_ago(0), None, 250.0)
    _price(db, bond, 1200.0)

    rows = client.get("/returns/breakdown").json()["breakdown"]
    assert [r["asset_type"] for r in rows] == ["GOLD"]
    assert (rows[0]["total_current_value"], rows[0]["alltime_pnl"]) == (23000.0, 3250.0)
    for types in ("GOLD", "GOLD,SGB"):
        page = client.get(f"/returns/overview?types={types}").json()
        assert (page["total_current_value"], page["alltime_pnl"], page["xirr"]) == (
            23000.0, 3250.0, rows[0]["xirr"])
    assert {g["asset_type"] for g in client.get("/overview/gainers").json()["gainers"]} == {"GOLD"}

    start = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
    tax = client.get(f"/tax/summary?fy={start}-{(start + 1) % 100:02d}&member_id={member}").json()
    assert (tax["interest"]["total_interest"], tax["stcg"]["total_gain"]) == (pytest.approx(250.0), 0)


def test_sovereign_gold_bonds_have_a_live_price_feed():
    from app.models.asset import AssetType
    from app.services.price_feed import FETCHER_REGISTRY
    assert type(FETCHER_REGISTRY[AssetType.SGB]) is type(FETCHER_REGISTRY[AssetType.GOLD])
