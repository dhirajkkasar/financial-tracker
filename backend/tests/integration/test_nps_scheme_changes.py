"""NPS renames its schemes and moves holdings between plans; each must stay one holding."""
from datetime import date

import pytest

from app.models.asset import AssetClass, AssetType
from app.repositories.unit_of_work import UnitOfWork
from tests.factories import make_member

HDFC_E = "NPS TRUST- A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER II"
OUT = "11-Jul-2026,Scheme change as per Regulatory Guidelines (Dormancy),(4500.00),45.0000,(100.0000)"
IN = "11-Jul-2026,Credit of units in Direct scheme Credit of units as per Regulatory Guidelines Dormancy,4500.00,45.0450,99.9001"


def statement(*schemes, tier="II"):
    """Each scheme is (name, opening, rows, closing)."""
    body = "".join(f"\n{name}\nDate,Description,Amount (in Rs),NAV,Units\n01-Apr-2026,Opening balance,,,{opening}\n"
                   + "".join(r + "\n" for r in rows) + f"21-Dec-2026,Closing Balance,,,{closing}\n"
                   for name, opening, rows, closing in schemes)
    return f"NPS Transaction Statement for Tier {tier} Account\n\nTransaction Details\n{body}"


@pytest.fixture
def member(db):
    m = make_member(db); db.commit()
    return m.id


def stored(db, member, name, identifier, units=100.0):
    with UnitOfWork(db) as uow:
        a = uow.assets.create(name=name, identifier=identifier, asset_type=AssetType.NPS, asset_class=AssetClass.DEBT,
                              currency="INR", is_active=True, member_id=member)
        uow.transactions.create(txn_id=f"old{a.id}", asset_id=a.id, type="CONTRIBUTION", date=date(2024, 1, 6),
                                units=units, price_per_unit=30.0, amount_inr=-round(units * 3000), charges_inr=0, notes="Tier II")
        return a.id


def load(client, member, text):
    p = client.post(f"/import/preview-file?source=nps&format=csv&member_id={member}", files={"file": ("n.csv", text.encode())})
    assert p.status_code == 200, p.text
    r = client.post(f"/import/commit-file/{p.json()['preview_id']}?accept_risks=true")
    assert r.status_code == 200 and r.json()["errors"] == [], r.text
    return p.json(), r.json()


def holdings(db, member):
    db.expire_all()
    sign = {"CONTRIBUTION": 1, "SWITCH_IN": 1, "BILLING": -1, "SWITCH_OUT": -1, "WITHDRAWAL": -1}
    uow = UnitOfWork(db)
    return [(a.id, a.name, a.identifier, round(sum(sign[t.type.value] * t.units for t in uow.transactions.list_by_asset(a.id)), 4))
            for a in uow.assets.list(asset_type=AssetType.NPS, member_ids=[member])]


@pytest.mark.parametrize("old_name, code", [
    ("HDFC PENSION MANAGEMENT COMPANY LIMITED SCHEME E - TIER II", "SM008004"),
    ("DFC PENSION MANAGEMENT COMPANY LIMITED SCHEME E - TIER II", "SM008004"),      # stored name damaged; the code is not
    (HDFC_E, HDFC_E),
])
def test_renamed_scheme_continues_the_same_holding(client, db, member, old_name, code):
    asset = stored(db, member, old_name, code)
    load(client, member, statement((f"{HDFC_E} POP", "100.0000", ["07-Jul-2026,By Contribution for June2026,450.00,45.0000,10.0000"], "110.0000")))
    assert holdings(db, member) == [(asset, old_name, code, 110.0)]


def test_move_to_the_direct_plan_stays_one_holding_and_takes_the_new_name(client, db, member):
    asset = stored(db, member, "HDFC PENSION MANAGEMENT COMPANY LIMITED SCHEME E - TIER II", "SM008004")
    text = statement((f"{HDFC_E} POP", "100.0000", [OUT], "0.0000"),
                     (f"{HDFC_E} DIRECT", "0.0000", [IN, "06-Oct-2026,Billing for Q2 2026-2027,(4.50),45.0000,(0.1000)"], "99.8001"))
    p, r = load(client, member, text)
    assert r["inserted"] == 3 and p["warnings"] == []
    # The new name is what finds the DIRECT plan's own price.
    assert holdings(db, member) == [(asset, f"{HDFC_E} DIRECT", f"{HDFC_E} DIRECT", 99.8001)]
    _, again = load(client, member, text)
    assert again["inserted"] == 0
    assert holdings(db, member)[0][1] == f"{HDFC_E} DIRECT"


def test_other_tier_class_manager_or_member_is_another_holding(client, db, member):
    ravi = make_member(db, pan="PQRSX6789Z", name="Ravi"); db.commit()
    stored(db, member, "HDFC SCHEME E - TIER I", "SM008001")
    stored(db, member, "HDFC SCHEME G - TIER II", "SM008006")
    stored(db, member, "SBI PENSION FUND SCHEME E - TIER II", "SM001006")
    stored(db, ravi.id, "HDFC SCHEME E - TIER II", "SM008004")
    row = "07-Jul-2026,By Contribution for June2026,450.00,45.0000,10.0000"
    load(client, member, statement((f"{HDFC_E} POP", "0.0000", [row], "10.0000")))
    assert [h[3] for h in holdings(db, member)] == [100.0, 100.0, 100.0, 10.0]


def test_same_rows_under_the_new_scheme_name_are_not_added_twice(client, db, member):
    row = "07-Jul-2025,By Contribution for June2025,450.00,45.0000,10.0000"
    load(client, member, statement((HDFC_E, "0.0000", [row, row], "20.0000")))
    first = holdings(db, member)
    p, r = load(client, member, statement((f"{HDFC_E} POP", "0.0000", [row, row, row.replace("Jul", "Aug")], "30.0000")))
    assert (p["new_count"], p["duplicate_count"], r["inserted"]) == (1, 2, 1)
    assert holdings(db, member)[0][3] == first[0][3] + 10


def test_row_that_is_not_understood_and_wrong_total_are_reported(client, member):
    p, _ = load(client, member, statement((f"{HDFC_E} POP", "100.0000", ["07-Jul-2026,Something new,450.00,45.0000,10.0000"], "110.0000")))
    assert any("Something new" in w for w in p["warnings"])
    assert any("do not add up" in w for w in p["warnings"])
