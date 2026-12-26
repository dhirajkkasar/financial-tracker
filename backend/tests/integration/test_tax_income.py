"""A total income a member typed sets their slab rate and surcharge; a year without one uses the last known.

The split into salary, rent and other is in test_tax_other_income.py.
"""
import pytest

NOTHING = (0, None)


@pytest.fixture
def member(client):
    return client.post("/members", json={"pan": "ABCDE1234F", "name": "Asha"}).json()["id"]


def save(client, member, fy, income):
    return client.put("/tax/income", json={"member_id": member, "fy": fy, "total_income_inr": income})


def income(client, member, fy):
    s = client.get(f"/tax/summary?fy={fy}&member_id={member}").json()
    return s["total_income_inr"], next((l["fy"] for l in s["other_income"]["lines"]), None)


def test_saved_income_is_used_and_can_be_changed(client, member):
    assert income(client, member, "2026-27") == NOTHING
    assert save(client, member, "2026-27", 13_000_000).status_code == 200
    assert income(client, member, "2026-27") == (13_000_000, "2026-27")
    save(client, member, "2026-27", 14_000_000)
    assert income(client, member, "2026-27") == (14_000_000, "2026-27")


def test_a_year_without_income_uses_the_latest_earlier_year(client, member):
    save(client, member, "2024-25", 9_000_000)
    save(client, member, "2025-26", 11_000_000)
    assert income(client, member, "2027-28") == (11_000_000, "2025-26")
    assert income(client, member, "2025-26") == (11_000_000, "2025-26")


def test_later_years_and_other_members_are_never_borrowed_from(client, member):
    other = client.post("/members", json={"pan": "PQRSX6789K", "name": "Ravi"}).json()["id"]
    save(client, member, "2026-27", 13_000_000)
    assert income(client, member, "2025-26") == NOTHING
    assert income(client, other, "2026-27") == NOTHING


def test_income_lowers_the_surcharge_on_slab_taxed_gains(client, member):
    a = client.post("/assets", json={"name": "US", "identifier": "US", "asset_type": "STOCK_US",
        "asset_class": "EQUITY", "currency": "INR", "member_id": member}).json()["id"]
    for kind, day, rate in (("BUY", "2025-05-01", 100.0), ("SELL", "2025-06-01", 1100.0)):
        client.post(f"/assets/{a}/transactions", json={"type": kind, "date": day, "units": 100,
            "price_per_unit": rate, "amount_inr": 100 * rate})
    tax = lambda: client.get(f"/tax/summary?fy=2025-26&member_id={member}").json()["total_tax"]
    save(client, member, "2025-26", 25_000_000)
    assert tax() == pytest.approx(39_000)                 # 30% + 25% surcharge + 4% cess
    save(client, member, "2025-26", 13_000_000)
    assert tax() == pytest.approx(35_880)                 # 15% surcharge


@pytest.mark.parametrize("body,status", [
    ({"fy": "2026-27", "total_income_inr": -1}, 422),
    ({"fy": "bad", "total_income_inr": 100}, 422),
    ({"member_id": 9999, "fy": "2026-27", "total_income_inr": 100}, 404),
])
def test_bad_input_is_refused(client, member, body, status):
    assert client.put("/tax/income", json={"member_id": member, **body}).status_code == status


def test_taxable_epf_interest_is_interest_and_not_a_capital_gain(client, member, db):
    from datetime import date
    from app.models.interest_rate import InstrumentType, InterestRate
    db.add(InterestRate(instrument=InstrumentType.EPF, rate_pct=8.25, effective_from=date(2021, 4, 1), fy_label="x"))
    db.commit()
    a = client.post("/assets", json={"name": "EPF", "identifier": "E1", "asset_type": "EPF",
        "asset_class": "DEBT", "currency": "INR", "member_id": member}).json()["id"]
    for kind, day, amount, notes in (("CONTRIBUTION", "2025-04-30", 400_000, "Employee Share"),
                                     ("CONTRIBUTION", "2025-04-30", 390_000, "Employer Share"),
                                     ("INTEREST", "2026-03-31", 30_000, "Employee Interest")):
        assert client.post(f"/assets/{a}/transactions", json={"type": kind, "date": day, "amount_inr": amount, "notes": notes}).status_code < 300
    s = client.get(f"/tax/summary?fy=2025-26&member_id={member}").json()
    assert s["stcg"]["assets"] == [] and [r["key"] for r in s["estimate"]["rows"]] == ["interest"]
    assert s["interest"]["total_interest"] == pytest.approx(150_000 * 0.0825 * 11 / 12)


@pytest.mark.parametrize("written", ["2025-2026", "2025-026"])
def test_a_year_may_be_written_another_way(client, member, written):
    assert save(client, member, written, 9_000_000).json()["fy"] == "2025-26"
    summary = client.get(f"/tax/summary?fy={written}&member_id={member}")
    assert (summary.status_code, summary.json()["fy"], summary.json()["total_income_inr"]) == (200, "2025-26", 9_000_000)
