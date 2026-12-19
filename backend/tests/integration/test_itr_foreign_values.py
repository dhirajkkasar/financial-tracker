"""Filling Schedule FA from market data, through the API."""
from datetime import date, timedelta

import pytest

from app.engine.itr.foreign_valuation import MarketHistory
from app.models.asset import AssetType
from app.models.transaction import TransactionType as T
from app.services.foreign_market_data import ForeignMarketData
from tests.factories import ITR_IDENTITY, make_member
from tests.integration.test_itr_losses_and_foreign_assets import _asset

DAYS = [date(2024, 12, 20) + timedelta(days=i) for i in range(377)]


@pytest.fixture
def market(monkeypatch):
    history = MarketHistory(closes={d: 10.0 for d in DAYS}, dividends={date(2025, 5, 5): 1.0},
                            name="Acme Inc", address="1 Main St, Seattle, WA", zip_code="98109")
    monkeypatch.setattr(ForeignMarketData, "history", lambda self, symbol, start: history)
    monkeypatch.setattr(ForeignMarketData, "usd_rates", lambda self: {d: 80.0 for d in DAYS})


def _return(client, db, fy="2025-26"):
    m = make_member(db, pan="ABCPE1234F")
    _asset(db, m, AssetType.STOCK_US, [(T.VEST, "2023-03-15", 10, -5_000)])
    rid = client.post("/itr/returns", json={"member_id": m.id, "fy": fy}).json()["id"]
    client.put(f"/itr/returns/{rid}/input", json=ITR_IDENTITY)
    return rid


def test_filling_clears_the_blocker_and_reaches_the_form(client, db, market):
    rid = _return(client, db)
    assert client.post(f"/itr/returns/{rid}/assemble").json()["blockers"]
    for _ in range(2):                                              # repeatable
        r = client.post(f"/itr/returns/{rid}/foreign-values")
        assert r.status_code == 200, r.text
        row, = r.json()["input"]["foreign"]["fa_asset_overrides"]
        assert (row["asset"], row["entity"], row["zip_code"]) == ("ACME", "Acme Inc", "98109")
        assert (row["peak"], row["closing"], row["gross_paid"]) == (8_000, 8_000, 800)
    assert any("dividend" in n for n in r.json()["warnings"])
    assert client.post(f"/itr/returns/{rid}/assemble").json()["blockers"] == []
    assert client.post(f"/itr/returns/{rid}/generate").status_code == 200
    fa = client.get(f"/itr/returns/{rid}/json").json()["ITR"]["ITR2"]["ScheduleFA"]
    row = fa["DtlsForeignEquityDebtInterest"][0]
    assert (row["NameOfEntity"], row["PeakBalanceDuringPeriod"], row["InitialValOfInvstmnt"],
            row["InterestAcquiringDate"]) == ("Acme Inc", 8_000, 5_000, "2023-03-15")


def test_typed_values_are_kept(client, db, market):
    rid = _return(client, db)
    client.put(f"/itr/returns/{rid}/input", json={"foreign": {"fa_asset_overrides": [
        {"asset": "ACME", "entity": "ACME", "peak": 9_999, "address": "Typed"}]}})
    row, = client.post(f"/itr/returns/{rid}/foreign-values").json()["input"]["foreign"]["fa_asset_overrides"]
    assert (row["peak"], row["closing"], row["address"], row["entity"]) == (9_999, 8_000, "Typed", "Acme Inc")


def test_rows_typed_in_dollars_are_left_alone(client, db, market):
    rid = _return(client, db)
    typed = {"asset": "ACME", "currency": "USD", "fx_rate": 80, "peak": 5}
    client.put(f"/itr/returns/{rid}/input", json={"foreign": {"fa_asset_overrides": [typed]}})
    r = client.post(f"/itr/returns/{rid}/foreign-values").json()
    assert r["input"]["foreign"]["fa_asset_overrides"] == [typed]
    assert any("ACME" in n for n in r["warnings"])


def test_an_unfinished_year_is_refused(client, db, market):
    rid = _return(client, db, fy="2027-28")
    r = client.post(f"/itr/returns/{rid}/foreign-values")
    assert r.status_code == 422
    assert "31 December 2027" in r.json()["error"]["message"]


def test_one_failing_share_does_not_stop_the_others(client, db, market, monkeypatch):
    rid = _return(client, db)

    def _fail(self, symbol, start):
        raise ValueError("No price history found")
    monkeypatch.setattr(ForeignMarketData, "history", _fail)
    r = client.post(f"/itr/returns/{rid}/foreign-values")
    assert r.status_code == 200
    assert any("ACME" in n and "price history" in n for n in r.json()["warnings"])
    assert r.json()["input"]["foreign"]["fa_asset_overrides"] == []
