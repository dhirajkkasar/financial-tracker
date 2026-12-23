"""Harvesting: what can still be sold this year to save tax, in the order the tax law sells it.

The income is Rs 2.5 crore, so slab gains are taxed at 30%. Expected tax is worked out by hand:
special rates carry 15% surcharge (capped), slab rates 25%, then 4% cess.
"""
from datetime import date, datetime, timedelta

import pytest

from app.repositories.unit_of_work import UnitOfWork

TODAY = date.today()
START = TODAY.year if TODAY.month >= 4 else TODAY.year - 1
FY = f"{START}-{(START + 1) % 100:02d}"
SPECIAL, SLAB = 1.15 * 1.04, 1.25 * 1.04
OLD, RECENT = 800, 30          # days ago: long-term and short-term for every asset type


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture
def holding(client, db):
    member = client.post("/members", json={"pan": "ABCDE1234F", "name": "Asha"}).json()["id"]
    client.put("/tax/income", json={"member_id": member, "fy": FY, "total_income_inr": 25_000_000})
    count = iter(range(100))

    def make(type_, buys, price, sells=(), cls="EQUITY", identifier=None):
        """buys/sells: (days ago, units, price per unit), oldest first."""
        a = client.post("/assets", json={
            "name": f"{type_}{next(count)}", "identifier": identifier or f"ID{next(count)}", "asset_type": type_,
            "asset_class": cls, "currency": "INR", "member_id": member}).json()["id"]
        for kind, rows in (("BUY", buys), ("SELL", sells)):
            for days, units, rate in rows:
                r = client.post(f"/assets/{a}/transactions", json={
                    "type": kind, "date": ago(days), "units": units, "price_per_unit": rate,
                    "amount_inr": units * rate})
                assert r.status_code == 201, r.text
        with UnitOfWork(db) as uow:
            uow.price_cache.upsert(asset_id=a, price_inr=round(price * 100), source="test",
                                   fetched_at=datetime.utcnow(), is_stale=False)
        return a

    make.harvest = lambda: client.get(f"/tax/harvest-opportunities?member_id={member}").json()
    make.summary = lambda: client.get(f"/tax/summary?fy={FY}&member_id={member}").json()
    return make


# ── Profit harvesting: the yearly Rs 1.25 lakh exemption ──────────────────────

def test_sells_just_enough_units_to_use_the_exemption(holding):
    a = holding("MF", [(OLD, 1000, 100.0)], price=300.0)          # Rs 200 gain a unit
    profit = holding.harvest()["profit"]
    assert (profit["exemption_limit"], profit["exemption_used"], profit["exemption_remaining"]) == (125000, 0, 125000)
    row, = profit["opportunities"]
    assert (row["asset_id"], row["units_to_sell"], row["gain"], row["sale_value"]) == (a, 625.0, 125000.0, 187500.0)
    assert row["tax_saved"] == pytest.approx(125000 * 0.125 * SPECIAL, abs=0.01)


def test_gains_already_booked_this_year_use_up_the_exemption(holding):
    if (TODAY - date(START, 4, 1)).days < 5:
        pytest.skip("needs a sale inside the current tax year")
    holding("STOCK_IN", [(OLD, 100, 100.0)], price=1100.0, sells=[(1, 100, 1100.0)])      # Rs 1,00,000 booked
    holding("MF", [(OLD, 1000, 100.0)], price=300.0)
    profit = holding.harvest()["profit"]
    assert (profit["exemption_used"], profit["exemption_remaining"]) == (100000, 25000)
    assert [r["gain"] for r in profit["opportunities"]] == [25000.0]


def test_only_long_term_indian_equity_qualifies(holding):
    holding("MF", [(RECENT, 100, 100.0)], price=300.0)                                    # short-term
    holding("MF", [(OLD, 100, 100.0)], price=300.0, cls="DEBT")
    holding("MF", [(OLD, 100, 100.0)], price=300.0, identifier="INF247L01AG2")            # overseas index fund
    holding("STOCK_US", [(OLD, 100, 100.0)], price=300.0)
    assert holding.harvest()["profit"]["opportunities"] == []


def test_oldest_units_are_sold_first_even_when_they_are_at_a_loss(holding):
    """Shares are sold first-in first-out: the gain behind a losing lot comes with that loss."""
    holding("STOCK_IN", [(OLD + 10, 10, 500.0), (OLD, 10, 100.0)], price=400.0)           # −1,000 then +3,000
    row, = holding.harvest()["profit"]["opportunities"]
    assert (row["units_to_sell"], row["gain"]) == (20, 2000.0)


def test_whole_shares_only(holding):
    holding("STOCK_IN", [(OLD, 100, 1000.0)], price=4000.0)                               # 41.67 shares would be exact
    row, = holding.harvest()["profit"]["opportunities"]
    assert (row["units_to_sell"], row["gain"]) == (41, 123000.0)


def test_units_held_for_exactly_a_year_are_not_yet_long_term(holding):
    exactly = (TODAY - TODAY.replace(year=TODAY.year - 1, day=min(TODAY.day, 28))).days if TODAY.day <= 28 else 365
    holding("MF", [(exactly, 100, 100.0)], price=300.0)
    assert holding.harvest()["profit"]["opportunities"] == []


# ── Loss harvesting ───────────────────────────────────────────────────────────

def test_a_loss_hidden_behind_older_gains_cannot_be_harvested(holding):
    holding("MF", [(OLD, 100, 100.0), (RECENT, 10, 350.0)], price=300.0)                  # +20,000 then −500
    assert holding.harvest()["opportunities"] == []


def test_indian_shares_sell_up_to_the_point_of_greatest_loss(holding):
    a = holding("STOCK_IN", [(OLD + 10, 10, 500.0), (OLD, 10, 100.0)], price=400.0)
    row, = holding.harvest()["opportunities"]
    assert (row["asset_id"], row["units_to_sell"], row["unrealised_loss"], row["lt_loss"], row["st_loss"]) == (
        a, 10, 1000.0, 1000.0, 0.0)
    assert row["tax_saved"] == 0                 # nothing booked to set it against: it carries forward


def test_us_lots_can_be_picked_individually(holding):
    holding("STOCK_US", [(OLD, 10, 100.0), (RECENT, 10, 350.0)], price=300.0)
    row, = holding.harvest()["opportunities"]
    assert (row["units_to_sell"], row["st_loss"]) == (10, 500.0)


def test_a_loss_saves_nothing_for_someone_who_owes_no_tax(holding, client):
    client.put("/tax/income", json={"member_id": 1, "fy": FY, "other_income": {}})
    holding("STOCK_US", [(RECENT, 100, 100.0)], price=1100.0, sells=[(1, 100, 1100.0)])   # 1,00,000: under the free slab
    holding("STOCK_US", [(RECENT, 100, 500.0)], price=100.0)
    row, = holding.harvest()["opportunities"]
    assert (row["unrealised_loss"], row["tax_saved"]) == (40000, 0)


def test_pension_units_cannot_be_harvested(holding):
    holding("NPS", [(RECENT, 10, 350.0)], price=300.0, cls="DEBT")
    assert holding.harvest()["opportunities"] == []


# ── Losses must lower the tax estimate ────────────────────────────────────────

def test_booking_the_suggested_loss_lowers_the_tax_by_the_amount_shown(holding, client):
    if (TODAY - date(START, 4, 1)).days < 5:
        pytest.skip("needs a sale inside the current tax year")
    holding("STOCK_US", [(RECENT, 100, 100.0)], price=1100.0, sells=[(1, 100, 1100.0)])   # 1,00,000 at slab
    before = holding.summary()["total_tax"]
    assert before == pytest.approx(100000 * 0.30 * SLAB)
    loser = holding("STOCK_US", [(RECENT, 100, 500.0)], price=100.0)                      # −40,000
    row, = holding.harvest()["opportunities"]
    assert row["tax_saved"] == pytest.approx(40000 * 0.30 * SLAB, abs=0.01)
    client.post(f"/assets/{loser}/transactions", json={
        "type": "SELL", "date": TODAY.isoformat(), "units": 100, "price_per_unit": 100.0, "amount_inr": 10000.0})
    after = holding.summary()
    assert after["stcg"]["net_gain_after_setoff"] == pytest.approx(60000)
    assert before - after["total_tax"] == pytest.approx(row["tax_saved"], abs=0.01)


def test_long_term_losses_are_set_off_before_the_exemption(holding):
    if (TODAY - date(START, 4, 1)).days < 5:
        pytest.skip("needs a sale inside the current tax year")
    holding("STOCK_IN", [(OLD, 100, 1000.0)], price=3000.0, sells=[(1, 100, 3000.0)])     # +2,00,000
    holding("STOCK_IN", [(OLD, 100, 1000.0)], price=500.0, sells=[(1, 100, 500.0)])       # −50,000
    s = holding.summary()
    assert s["ltcg"]["ltcg_exemption_used"] == 125000
    assert s["total_tax"] == pytest.approx(25000 * 0.125 * SPECIAL)


# ── Fund type decides the tax ─────────────────────────────────────────────────

def test_gold_etf_held_over_a_year_is_long_term_on_the_tax_and_detail_pages(holding, client):
    etf = holding("GOLD", [(500, 10, 100.0)], price=80.0, cls="GOLD", identifier="INF204KB17I5")
    coin = holding("GOLD", [(500, 10, 100.0)], price=80.0, cls="GOLD", identifier="MyCoins")
    rows = {r["asset_id"]: r for r in holding.harvest()["opportunities"]}
    assert (rows[etf]["lt_loss"], rows[coin]["st_loss"]) == (200.0, 200.0)
    returns = {a: client.get(f"/assets/{a}/returns").json() for a in (etf, coin)}
    assert (returns[etf]["lt_unrealised_gain"], returns[coin]["st_unrealised_gain"]) == (-200.0, -200.0)
