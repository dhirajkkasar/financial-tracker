"""The year's estimated tax by kind of income, what was paid towards it, and the payments the user records."""
from datetime import date

import pytest

from app.engine.tax_engine import next_advance_tax_date
from tests.integration.test_returns_consistency import _asset, _close, _txn

FY = "2025-26"
INCOME = 4_000_000          # 30% slab, no surcharge: 31.2% with cess


@pytest.fixture
def member(client):
    m = client.post("/members", json={"pan": "ABCDE1234F", "name": "Asha"}).json()["id"]
    client.put("/tax/income", json={"member_id": m, "fy": FY, "total_income_inr": INCOME})
    return m


def _sold(client, member, name, type_, bought, sold, cost, got, cls="EQUITY"):
    a = _asset(client, asset_type=type_, asset_class=cls, name=name, identifier=name, member_id=member)
    _txn(client, a, "BUY", bought, 10, -float(cost))
    _txn(client, a, "SELL", sold, 10, float(got))
    return a


def _estimate(client, member, fy=FY):
    s = client.get(f"/tax/summary?fy={fy}&member_id={member}").json()
    return s, {r["key"]: r for r in s["estimate"]["rows"]}


def _pay(client, member, **kw):
    return client.post("/tax/payments", json={"member_id": member, "fy": FY, "kind": "ADVANCE", "amount_inr": 5000, **kw})


def test_rows_add_up_to_the_total_with_cess(client, member):
    _sold(client, member, "OLD", "STOCK_IN", "2023-01-02", "2025-06-02", 100000, 325000)      # +2,25,000 long term
    _sold(client, member, "NEW", "STOCK_IN", "2025-04-02", "2025-06-02", 100000, 110000)      # +10,000 short term
    s, rows = _estimate(client, member)
    lt = rows["ltcg_112a"]
    assert (lt["amount_inr"], lt["taxable_inr"]) == (225000, 100000)        # 1,25,000 is tax-free
    assert lt["tax_inr"] == pytest.approx(13000)                             # 12.5% + 4% cess
    assert rows["stcg_111a"]["tax_inr"] == pytest.approx(2080)               # 20% + 4%
    assert [h["asset_name"] for h in lt["holdings"]] == ["OLD"]
    assert s["estimate"]["total_tax_inr"] == pytest.approx(15080)
    assert s["total_tax"] == pytest.approx(15080)


def test_dividends_are_taxed_at_the_slab(client, member):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="PAYER", identifier="PAYER", member_id=member)
    _txn(client, a, "BUY", "2024-01-02", 10, -1000.0)
    _txn(client, a, "DIVIDEND", "2025-08-01", 10, 10000.0)
    _txn(client, a, "DIVIDEND", "2024-08-01", 10, 777.0)          # another year
    s, rows = _estimate(client, member)
    assert (rows["dividends"]["amount_inr"], rows["dividends"]["taxable_inr"]) == (10000, 10000)
    assert rows["dividends"]["tax_inr"] == pytest.approx(3120)
    assert s["estimate"]["total_tax_inr"] == pytest.approx(3120)


def test_a_loss_is_shown_and_lowers_what_is_taxable(client, member):
    _sold(client, member, "UP", "STOCK_IN", "2025-04-02", "2025-06-02", 100000, 150000)
    _sold(client, member, "DOWN", "STOCK_IN", "2025-04-02", "2025-06-02", 100000, 70000)
    _, rows = _estimate(client, member)
    assert (rows["stcg_111a"]["amount_inr"], rows["stcg_111a"]["taxable_inr"]) == (20000, 20000)
    assert {h["asset_name"]: h["amount_inr"] for h in rows["stcg_111a"]["holdings"]} == {"UP": 50000, "DOWN": -30000}


def test_surcharge_is_part_of_each_row(client, member):
    client.put("/tax/income", json={"member_id": member, "fy": FY, "total_income_inr": 25_000_000})
    _sold(client, member, "US", "STOCK_US", "2025-05-01", "2025-06-01", 10000, 110000)        # slab: 25% surcharge
    _sold(client, member, "NEW", "STOCK_IN", "2025-04-02", "2025-06-02", 100000, 200000)      # capped at 15%
    s, rows = _estimate(client, member)
    assert rows["stcg_slab"]["tax_inr"] == pytest.approx(100000 * .30 * 1.25 * 1.04)
    assert rows["stcg_111a"]["tax_inr"] == pytest.approx(100000 * .20 * 1.15 * 1.04)
    assert sum(r["tax_inr"] for r in rows.values()) == pytest.approx(s["estimate"]["total_tax_inr"])


def test_payments_are_taken_off(client, member):
    _sold(client, member, "NEW", "STOCK_IN", "2025-04-02", "2025-06-02", 100000, 200000)      # tax 20,800
    first = _pay(client, member, amount_inr=5000.5, paid_on="2025-06-14", reference="00123")
    assert first.status_code == 201, first.text
    _pay(client, member, kind="TDS", description="Bank deposits", amount_inr=1000)
    _pay(client, member, fy="2024-25", amount_inr=99)
    e = _estimate(client, member)[0]["estimate"]
    assert [(p["kind"], p["amount_inr"], p["paid_on"]) for p in e["payments"]] == [("TDS", 1000, None), ("ADVANCE", 5000.5, "2025-06-14")]
    assert e["paid_inr"] == 6000.5
    assert e["still_to_pay_inr"] == pytest.approx(20800 - 6000.5)
    assert client.delete(f"/tax/payments/{first.json()['id']}").status_code == 204
    assert _estimate(client, member)[0]["estimate"]["paid_inr"] == 1000
    assert client.delete("/tax/payments/999").status_code == 404


def test_payments_belong_to_one_person(client, member):
    other = client.post("/members", json={"pan": "PQRSX6789K", "name": "Ravi"}).json()["id"]
    _pay(client, member)
    assert _estimate(client, other)[0]["estimate"]["payments"] == []


@pytest.mark.parametrize("bad,status", [
    ({"amount_inr": 0}, 422), ({"kind": "GIFT"}, 422), ({"fy": "nope"}, 422), ({"member_id": 999}, 404),
])
def test_a_payment_that_makes_no_sense_is_refused(client, member, bad, status):
    assert _pay(client, member, **bad).status_code == status


@pytest.mark.parametrize("today,expected", [
    (date(2026, 4, 1), date(2026, 6, 15)), (date(2026, 6, 15), date(2026, 6, 15)), (date(2026, 6, 16), date(2026, 9, 15)),
    (date(2026, 12, 23), date(2027, 3, 15)), (date(2027, 3, 16), None), (date(2027, 2, 1), date(2027, 3, 15)),
])
def test_next_advance_tax_date_within_the_year(today, expected):
    assert next_advance_tax_date(today) == expected


def test_only_the_running_year_has_a_next_date(client, member):
    assert _estimate(client, member, "2024-25")[0]["estimate"]["next_advance_tax_date"] is None


# ── Small incomes. The income entered includes the interest, dividends and gains of the year ──

def _income(client, member, amount):
    client.put("/tax/income", json={"member_id": member, "fy": FY, "total_income_inr": amount})


def _dividend(client, member, amount):
    a = _asset(client, asset_type="STOCK_IN", asset_class="EQUITY", name="PAYER", identifier="PAYER", member_id=member)
    _txn(client, a, "BUY", "2024-01-02", 10, -1000.0)
    _txn(client, a, "DIVIDEND", "2025-08-01", 10, float(amount))


@pytest.mark.parametrize("income,tax", [
    (1_150_000, 0), (1_200_000, 0),
    (1_210_000, 10_000 * 1.04),                 # marginal relief: no more than the income above 12 lakh
    (1_600_000, 120_000 * 1.04),                # all of it: the 11 lakh of salary had none, thanks to the rebate
    (2_500_000, (400_000 * .25 + 100_000 * .30) * 1.04),      # the top five lakh of the income
])
def test_dividends_are_the_top_part_of_the_income_entered(client, member, income, tax):
    _income(client, member, income)
    _dividend(client, member, 500_000)
    s, rows = _estimate(client, member)
    assert s["estimate"]["total_tax_inr"] == pytest.approx(tax)
    assert rows["dividends"]["tax_inr"] - s["estimate"]["rebate_inr"] == pytest.approx(tax)


def test_surcharge_on_dividends_stops_at_15_percent(client, member):
    _income(client, member, 25_000_000)
    _dividend(client, member, 500_000)
    assert _estimate(client, member)[1]["dividends"]["tax_inr"] == pytest.approx(
        500_000 * .30 * 1.15 * 1.04, rel=.01)       # their share of the slab tax is an average, a little under 30%


def test_the_rebate_does_not_cover_equity_gains(client, member):
    _income(client, member, 1_000_000)
    _sold(client, member, "NEW", "STOCK_IN", "2025-04-02", "2025-06-02", 100_000, 400_000)
    s, _ = _estimate(client, member)
    assert (s["estimate"]["rebate_inr"], s["estimate"]["total_tax_inr"]) == (0, pytest.approx(62_400))


def test_a_huf_gets_no_rebate(client):
    huf = client.post("/members", json={"pan": "ABCHE1234F", "name": "Family"}).json()["id"]
    _income(client, huf, 1_000_000)
    _dividend(client, huf, 100_000)
    assert _estimate(client, huf)[0]["estimate"]["total_tax_inr"] == pytest.approx(10_400)


@pytest.mark.parametrize("income,taxable", [(300_000, 0), (400_000, 0), (500_000, 100_000), (900_000, 300_000)])
def test_the_unused_basic_exemption_comes_off_equity_gains(client, member, income, taxable):
    _income(client, member, income)
    _sold(client, member, "NEW", "STOCK_IN", "2025-04-02", "2025-06-02", 100_000, 400_000)       # +3,00,000
    s, rows = _estimate(client, member)
    assert rows["stcg_111a"]["taxable_inr"] == pytest.approx(taxable)
    assert s["estimate"]["total_tax_inr"] == pytest.approx(taxable * .20 * 1.04)


def test_a_payment_is_kept_under_the_usual_name_of_the_year(client, member):
    assert _pay(client, member, fy="2025-2026").status_code == 201
    assert _estimate(client, member)[0]["estimate"]["paid_inr"] == 5000
    assert _pay(client, member, amount_inr=0.001).status_code == 422
