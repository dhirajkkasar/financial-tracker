"""Statements overlap, get reworded and rename funds. Importing them must never double a holding."""
from datetime import date

import pytest

from app.importers.cas_importer import CASImporter
from app.models.asset import AssetClass, AssetType
from app.repositories.unit_of_work import UnitOfWork
from tests.cas_text import fund, statement
from tests.factories import make_member

ALPHA = "ABCDG-Alpha Growth Fund - Direct Plan (Non-Demat) - ISIN: INF000A01011(Advisor: DIRECT) Registrar : CAMS"
R1 = "10-Jan-2024 Purchase 1,000.00 100.000 10.0000 100.000"
R2 = "10-Feb-2024 Purchase 1,000.00 100.000 10.0000 200.000"
R3 = "10-Mar-2024 Purchase 1,000.00 100.000 10.0000 300.000"


@pytest.fixture(autouse=True)
def text_statements(monkeypatch):
    monkeypatch.setattr(CASImporter, "_extract_text", lambda self, b: b.decode())


@pytest.fixture
def asha(db):
    m = make_member(db); db.commit()
    return m.id


def preview(client, member, *funds):
    return client.post(f"/import/preview-file?source=cas&format=pdf&member_id={member}",
                       files={"file": ("cas.pdf", statement(*funds).encode())})


def load(client, member, *funds):
    p = preview(client, member, *funds)
    assert p.status_code == 200, p.text
    r = client.post(f"/import/commit-file/{p.json()['preview_id']}?accept_risks=true")
    assert r.status_code == 200 and r.json()["errors"] == [], r.text
    return p.json(), r.json()


def funds_of(db, member):
    db.expire_all()
    return UnitOfWork(db).assets.list(asset_type=AssetType.MF, member_ids=[member])


def txns(db, asset):
    return sorted(((str(t.date), t.type.value, t.units, t.amount_inr / 100)
                   for t in UnitOfWork(db).transactions.list_by_asset(asset.id)))


def test_overlapping_statement_adds_only_the_new_rows(client, db, asha):
    load(client, asha, fund([R1, R2], closing="200.000"))
    _, again = load(client, asha, fund([R2, R3], opening="100.000", closing="300.000"))
    assert (again["inserted"], again["skipped"]) == (1, 1)
    assert len(txns(db, funds_of(db, asha)[0])) == 3
    _, third = load(client, asha, fund([R1, R2, R3], closing="300.000"))
    assert third["inserted"] == 0


def _legacy(db, member, rows, isin="INF000A01011", name="Alpha Growth Fund - Direct Plan", **asset):
    """Rows as earlier versions stored them: unusable IDs, every reduction read as a purchase."""
    with UnitOfWork(db) as uow:
        a = uow.assets.create(name=name, identifier=isin, asset_type=AssetType.MF, asset_class=AssetClass.EQUITY,
                              currency="INR", is_active=True, member_id=member, **asset)
        for i, (d, type_, units, amount) in enumerate(rows):
            uow.transactions.create(txn_id=f"cas_{name}{i}", asset_id=a.id, type=type_, date=date.fromisoformat(d),
                                    units=units, price_per_unit=None, amount_inr=round(amount * 100), charges_inr=0, notes="old")
        return a.id


def test_rows_from_earlier_versions_are_recognised_and_corrected_in_place(client, db, asha):
    _legacy(db, asha, [("2024-01-10", "BUY", 100.0, -1000.0), ("2024-02-10", "BUY", 40.0, -480.0)])
    payout = "10-Feb-2024 Payment - Units Extinguished (480.00) (40.000) 12.0000 60.000"
    p, r = load(client, asha, fund([R1, payout], closing="60.000"))
    assert (p["new_count"], p["duplicate_count"], r["inserted"]) == (0, 2, 0)
    assert txns(db, funds_of(db, asha)[0]) == [
        ("2024-01-10", "BUY", 100.0, -1000.0), ("2024-02-10", "REDEMPTION", 40.0, 480.0)]
    _, again = load(client, asha, fund([R1, payout], closing="60.000"))
    assert again["inserted"] == 0


def test_two_equal_purchases_match_one_old_row_only_once(client, db, asha):
    _legacy(db, asha, [("2024-01-10", "BUY", 100.0, -1000.0)])
    twin = "10-Jan-2024 Purchase 1,000.00 100.000 10.0000 200.000"
    _, r = load(client, asha, fund([R1, twin], closing="200.000"))
    assert r["inserted"] == 1
    assert len(txns(db, funds_of(db, asha)[0])) == 2


def test_new_isin_for_the_same_scheme_stays_one_fund(client, db, asha, monkeypatch):
    monkeypatch.setattr("app.importers.cas_importer.lookup_by_isin", lambda isin: ("120304", "Debt Scheme - Liquid Fund"))
    monkeypatch.setattr("app.services.imports.orchestrator.lookup_by_isin", lambda isin: ("120304", "Debt Scheme - Liquid Fund"))
    load(client, asha, fund([R1], closing="100.000"))
    renamed = "ZZG-Omega Liquid Fund (Non-Demat) - ISIN: INF000A01029(Advisor: DIRECT) Registrar : CAMS"
    load(client, asha, fund([R2], scheme=renamed, opening="100.000", closing="200.000"))
    funds = funds_of(db, asha)
    assert [f.identifier for f in funds] == ["INF000A01029"]
    assert len(txns(db, funds[0])) == 2


SPLIT = ["19-Jun-2024 Switch Out Face value changed from Rs.1000.00 to Rs.100.00(To A (2,000.00) (200.000) 10.0000 0.000",
         "20-Jun-2024 Switch In Face value changed from Rs.1000.00 to Rs.100.00(From A 2,000.00 2,000.000 1.0000 2,000.000"]


@pytest.mark.parametrize("batches", [
    [([R1, R2, *SPLIT], "0.000")],
    [([R1, R2], "0.000"), (SPLIT, "200.000")],
    [([R2, *SPLIT], "100.000"), ([R1, R2, *SPLIT], "0.000")],
])
def test_face_value_change_rescales_earlier_units_exactly_once(client, db, asha, batches):
    for rows, opening in batches:
        load(client, asha, fund(rows, opening=opening, closing=rows[-1].split()[-1]))
    load(client, asha, fund([R1, R2, *SPLIT], closing="2,000.000"))
    held = [t for t in txns(db, funds_of(db, asha)[0]) if t[1] != "SPLIT"]
    assert held == [("2024-01-10", "BUY", 1000.0, -1000.0), ("2024-02-10", "BUY", 1000.0, -1000.0)]


def test_fund_stays_active_when_only_one_of_two_folios_is_empty(client, db, asha):
    out = "10-Feb-2024 Redemption (1,200.00) (100.000) 12.0000 0.000"
    load(client, asha, fund([R1], closing="100.000", folio="111 / 0"),
         fund([R1, out], closing="0.000", folio="222 / 0", nav_date="10-Feb-2024"))
    assert funds_of(db, asha)[0].is_active is True


def test_older_statement_does_not_reopen_a_closed_fund(client, db, asha):
    out = "10-Feb-2024 Redemption (1,200.00) (100.000) 12.0000 0.000"
    load(client, asha, fund([R1, out], closing="0.000", nav_date="10-Feb-2024"))
    load(client, asha, fund([R1], closing="100.000", nav_date="31-Jan-2024"))
    assert funds_of(db, asha)[0].is_active is False


def test_two_members_holding_the_same_fund_keep_separate_holdings(client, db, asha):
    ravi = make_member(db, pan="PQRSX6789Z", name="Ravi"); db.commit()
    load(client, asha, fund([R1], closing="100.000"))
    load(client, ravi.id, fund([R2], closing="100.000", opening="0.000", pan="PQRSX6789Z", folio="999 / 0"))
    assert len(funds_of(db, asha)) == len(funds_of(db, ravi.id)) == 1
    assert len(txns(db, funds_of(db, asha)[0])) == 1


def test_statement_of_another_pan_is_refused(client, asha):
    r = preview(client, asha, fund([R1], closing="100.000", pan="PQRSX6789Z"))
    assert r.status_code == 422
    assert "PAN" in r.text


def test_mixed_statement_imports_only_this_members_folios(client, db, asha):
    p, r = load(client, asha, fund([R1], closing="100.000"),
                fund([R2], closing="100.000", pan="PQRSX6789Z", folio="999 / 0"))
    assert r["inserted"] == 1
    assert any("another PAN" in w for w in p["warnings"])


def test_name_that_was_only_an_isin_is_replaced(client, db, asha):
    _legacy(db, asha, [("2024-01-10", "BUY", 100.0, -1000.0)], name="INF000A01011")
    load(client, asha, fund([R1], closing="100.000"))
    assert funds_of(db, asha)[0].name == "Alpha Growth Fund - Direct Plan"
