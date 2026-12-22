"""An FD advice creates the FD, recognises one entered by hand, and corrects it when the bank disagrees."""
from datetime import date

import pytest

from app.models.asset import AssetClass, AssetType
from app.repositories.unit_of_work import UnitOfWork
from tests.factories import make_member
from tests.fd_advices import hdfc, hdfc_branch, icici, sbi
from tests.inbox_fakes import pdf


@pytest.fixture
def member(db):
    m = make_member(db); db.commit()
    return m.id


@pytest.fixture(autouse=True)
def today(monkeypatch):
    class Fixed(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 21)
    monkeypatch.setattr("app.services.imports.post_processors.fd.date", Fixed)


def preview(client, member, source, content):
    return client.post(f"/import/preview-file?source={source}&format=pdf&member_id={member}", files={"file": ("fd.pdf", content)})


def load(client, member, source, content):
    p = preview(client, member, source, content)
    assert p.status_code == 200, p.text
    c = client.post(f"/import/commit-file/{p.json()['preview_id']}?accept_risks=true")
    assert c.status_code == 200 and c.json()["errors"] == [], c.text
    return p.json(), c.json()


def fds(db):
    db.expire_all()
    uow = UnitOfWork(db)
    found = []
    for a in uow.assets.list(asset_type=AssetType.FD, active=None):
        fd = uow.fd.get_by_asset_id(a.id)
        found.append((a.is_active, fd.bank, fd.principal_amount, fd.interest_rate_pct, fd.compounding.value, fd.start_date,
                      fd.maturity_date, fd.maturity_amount, fd.is_matured, len(uow.transactions.list_by_asset(a.id))))
    return found


def by_hand(db, member, maturity=date(2027, 1, 8), matured=False, amount=11439400, bank="SBI", identifier=None):
    with UnitOfWork(db) as uow:
        a = uow.assets.create(name="My FD", identifier=identifier, asset_type=AssetType.FD, asset_class=AssetClass.DEBT, currency="INR",
                              is_active=not matured, member_id=member)
        uow.fd.create(asset_id=a.id, bank=bank, fd_type="FD", principal_amount=10000000, interest_rate_pct=6.8, compounding="QUARTERLY",
                      start_date=date(2025, 1, 10), maturity_date=maturity, maturity_amount=amount, is_matured=matured)
        uow.transactions.create(txn_id=f"hand{a.id}", asset_id=a.id, type="CONTRIBUTION", date=date(2025, 1, 10), amount_inr=-10000000,
                                charges_inr=0)


SBI = (True, "SBI", 10000000, 6.8, "QUARTERLY", date(2025, 1, 10), date(2027, 1, 8), 11439400, False, 1)


def test_advice_creates_the_fd_once(client, db, member):
    p, c = load(client, member, "sbi_fd", sbi())
    assert (p["new_count"], p["warnings"], c["inserted"]) == (1, [], 1)
    assert p["transactions"][0]["amount_inr"] == -100000.0 and "12345678901" not in p["transactions"][0]["asset_name"]
    assert fds(db) == [SBI]
    p, c = load(client, member, "sbi_fd", sbi())
    assert (p["new_count"], p["duplicate_count"], c["inserted"]) == (0, 1, 0)
    assert fds(db) == [SBI]


def test_icici_advice(client, db, member):
    load(client, member, "icici_fd", icici())
    assert fds(db) == [(True, "ICICI", 50000000, 6.5, "QUARTERLY", date(2026, 3, 8), date(2029, 3, 9), 60681200, False, 1)]


def test_hdfc_advice(client, db, member):
    p, _ = load(client, member, "hdfc_fd", hdfc())
    assert p["warnings"] == []
    assert fds(db) == [(True, "HDFC", 25000000, 6.55, "QUARTERLY", date(2026, 12, 9), date(2028, 12, 10), 28474600, False, 1)]


def test_hdfc_advice_in_the_other_layout(client, db, member):
    p, _ = load(client, member, "hdfc_fd", hdfc_branch())
    assert p["warnings"] == []
    assert fds(db) == [(True, "HDFC", 10000000, 6.45, "QUARTERLY", date(2026, 5, 9), date(2027, 11, 9), 11010200, False, 1)]


def test_deposit_with_another_amount_from_the_same_day_is_pointed_out(client, db, member):
    by_hand(db, member)
    p, _ = load(client, member, "sbi_fd", sbi(principal="150000.00", maturity="171591.00"))
    assert p["new_count"] == 1 and any("My FD" in w and "₹100,000" in w for w in p["warnings"])
    # Once its account number is known, an FD is certainly a different one.
    assert load(client, member, "sbi_fd", sbi(principal="120000.00", maturity="137273.00", account="00000012345678903"))[0]["warnings"][1:] == []


def test_matured_deposit_is_stored_as_closed(client, db, member):
    load(client, member, "sbi_fd", sbi(start="10/01/2023", end="08/01/2025"))
    [fd] = fds(db)
    assert fd[0] is False and fd[8] is True


@pytest.mark.parametrize("bank", ["SBI", "SBI - Self", "State Bank of India"])
def test_fd_entered_by_hand_is_recognised_and_left_alone(client, db, member, bank):
    by_hand(db, member, bank=bank, amount=11437800)     # computed by the tracker, a few rupees off
    before = fds(db)
    p, c = load(client, member, "sbi_fd", sbi())
    assert (p["new_count"], p["duplicate_count"], p["warnings"], c["inserted"]) == (0, 1, [], 0)
    assert fds(db) == before


def test_wrong_maturity_date_is_shown_corrected_reopened_and_undoable(client, db, member):
    by_hand(db, member, maturity=date(2026, 12, 10), matured=True, amount=11380000)
    before = fds(db)
    p, c = load(client, member, "sbi_fd", sbi())
    assert any("10 Dec 2026" in w and "8 Jan 2027" in w for w in p["warnings"])
    assert fds(db) == [SBI]
    assert client.post(f"/import/batches/{c['batch_id']}/undo").status_code == 200
    assert fds(db) == before


def test_fd_closed_early_by_hand_stays_closed(client, db, member):
    by_hand(db, member, maturity=date(2027, 6, 1), matured=True)
    load(client, member, "sbi_fd", sbi())
    assert fds(db)[0][0] is False and fds(db)[0][8] is True


def test_two_equal_deposits_opened_the_same_day_are_both_kept(client, db, member):
    load(client, member, "sbi_fd", sbi(account="00000012345678901"))
    load(client, member, "sbi_fd", sbi(account="00000012345678902"))
    assert len(fds(db)) == 2
    assert load(client, member, "sbi_fd", sbi(account="00000012345678901"))[0]["duplicate_count"] == 1


def test_cannot_tell_which_of_two_stored_fds_it_is(client, db, member):
    by_hand(db, member); by_hand(db, member)
    before = fds(db)
    p, c = load(client, member, "sbi_fd", sbi())
    assert any("more than one" in w for w in p["warnings"]) and c["inserted"] == 0
    assert fds(db) == before


def test_another_members_equal_fd_is_not_matched(client, db, member):
    ravi = make_member(db, pan="PQRSX6789Z", name="Ravi"); db.commit()
    by_hand(db, ravi.id)
    load(client, member, "sbi_fd", sbi())
    assert len(fds(db)) == 2


def test_maturity_amount_far_from_the_rate_is_a_warning(client, member):
    p = preview(client, member, "sbi_fd", sbi(maturity="124394.00")).json()
    assert any("maturity amount" in w for w in p["warnings"])


@pytest.mark.parametrize("source, content, hint", [
    ("sbi_fd", sbi(special=False), "pays out interest"),
    ("icici_fd", icici(plan="Quarterly Payout"), "pays out interest"),
    ("hdfc_fd", hdfc(kind="MONTHLY INCOME"), "pays out interest"),
    ("hdfc_fd", hdfc_branch(maturity="100000.00"), "pays out interest"),
    ("hdfc_fd", pdf("HDFC Bank", "Deposit confirmation"), "layout"),
    ("sbi_fd", pdf("STATE BANK OF INDIA", "e-Special Term Deposit Advice"), "layout"),
    ("icici_fd", pdf("ICICI Bank", "Fixed Deposit Advice"), "layout"),
    ("icici_fd", b"%PDF-1.4 broken", "layout"),
])
def test_what_cannot_be_read_is_refused(client, member, source, content, hint):
    r = preview(client, member, source, content)
    assert r.status_code == 422 and hint in r.text
