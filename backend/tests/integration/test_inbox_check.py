"""Check now: emails in, holdings out, and anything uncertain left waiting with its reason."""
import pytest

from app.api.dependencies import get_backup, get_mailbox, get_secret_store
from app.database import Base
from app.main import app
from app.models.asset import AssetType
from app.repositories.unit_of_work import UnitOfWork
from tests.factories import make_member
from tests.fd_advices import hdfc, sbi
from tests.inbox_fakes import FakeMailbox, FakeSecretStore, mail, pdf

ASHA, HOME = "ABCDE1234F", "asha@home.example"
E1 = "NPS TRUST- A/C HDFC PENSION FUND MANAGEMENT LIMITED SCHEME E - TIER I POP"


def nps(opening, rows, closing, start="01-Apr-2026", end="30-Jun-2026"):
    body = "".join(f"{day},By Contribution for June2026,{units * 45:.2f},45.0000,{units:.4f}\n" for day, units in rows)
    return (f"NPS Transaction Statement for Tier I Account\nSubscriber Name,ASHA TESTER\n\nTransaction Details\n\n{E1}\n"
            f"Date,Description,Amount (in Rs),NAV,Units\n{start},Opening balance,,,{opening:.4f}\n{body}{end},Closing Balance,,,{closing:.4f}\n").encode()


Q1 = nps(0, [("07-May-2026", 10), ("08-Jun-2026", 10)], 20)
Q2 = nps(20, [("07-Jul-2026", 10)], 30, "01-Jul-2026", "30-Sep-2026")


class FakeBackup:
    def __init__(self):
        self.taken = 0

    def take(self):
        self.taken += 1
        return "copy.db"


@pytest.fixture
def members(db):
    ids = make_member(db, pan=ASHA, name="Asha").id, make_member(db, pan="PQRSX6789Z", name="Ravi").id
    db.commit()
    return ids


@pytest.fixture
def box():
    return FakeMailbox()


@pytest.fixture
def backup():
    return FakeBackup()


@pytest.fixture
def api(client, box, backup, members):
    app.dependency_overrides[get_secret_store] = lambda: FakeSecretStore()
    app.dependency_overrides[get_mailbox] = lambda: box
    app.dependency_overrides[get_backup] = lambda: backup
    assert client.put("/inbox/settings", json={"member_addresses": {members[0]: [HOME]}}).status_code == 200
    return client


def check(api, dry_run=False):
    r = api.post(f"/inbox/check?dry_run={str(dry_run).lower()}")
    assert r.status_code == 200, r.text
    return r.json()


def everything(db):
    db.expire_all()
    db.commit()
    return {t.name: [tuple(r) for r in db.execute(t.select())] for t in Base.metadata.sorted_tables if t.name != "job_runs"}


def waiting(api):
    return api.get("/inbox/files?status=waiting").json()


def units(db):
    db.expire_all()
    uow = UnitOfWork(db)
    return [sum(t.units for t in uow.transactions.list_by_asset(a.id)) for a in uow.assets.list(asset_type=AssetType.NPS)]


def holdings_count(db):
    db.expire_all()
    return len(UnitOfWork(db).assets.list(active=None))


def test_clean_file_is_saved_once_and_can_be_undone(api, box, db, backup):
    box.deliver(mail(HOME, ("fd.pdf", hdfc())))
    before = holdings_count(db)
    got = check(api)
    [f] = got["files"]
    assert (f["status"], f["kind"], f["added"], f["reasons"], got["dry_run"]) == ("saved", "hdfc_fd", 1, [], False)
    assert f["new"][0]["amount_inr"] == -250000.0
    assert holdings_count(db) == before + 1 and backup.taken == 1
    box.fetched.clear()
    assert check(api)["files"] == [] and box.fetched == [] and backup.taken == 1
    assert api.post(f"/import/batches/{f['batch_id']}/undo").status_code == 200
    assert holdings_count(db) == before and check(api)["files"] == []


def test_file_with_nothing_new_is_finished_without_a_batch(api, box, db, backup):
    box.deliver(mail(HOME, ("fd.pdf", hdfc())))
    check(api)
    box.deliver(mail(HOME, ("again.pdf", hdfc() + b"\n")))      # other bytes, same deposit
    [f] = check(api)["files"]
    assert (f["status"], f["added"], f["batch_id"]) == ("matched", 0, None)
    assert len(api.get("/import/batches").json()) == 1 and backup.taken == 1


@pytest.mark.parametrize("name, content, hint", [
    ("warning.pdf", hdfc(maturity="2,99,746.00"), "maturity amount"),
    ("error.pdf", hdfc(kind="MONTHLY INCOME"), "pays out interest"),
    ("rows.csv", nps(5, [("07-May-2026", 10)], 10), "do not add up"),
    ("history.csv", nps(100, [("07-May-2026", 10)], 110), "10.0000 units, the statement 110.0000"),
    ("whose.pdf", hdfc(pan="ZZZZZ9999Z"), "PAN that is not in the tracker"),
    ("unsupported.pdf", pdf("Consolidated Transaction Statement (CoTS)", "PAN ABCDE1234F"), "not supported yet"),
    ("unknown.pdf", pdf("Electricity bill"), "recognise"),
])
def test_each_doubt_alone_leaves_the_file_waiting_and_saves_nothing(api, box, db, backup, name, content, hint):
    box.deliver(mail(HOME, (name, content)))
    before = {k: v for k, v in everything(db).items() if k != "inbox_files"}
    [f] = check(api)["files"]
    assert f["status"] == "waiting" and len(f["reasons"]) == 1 and hint in f["reasons"][0]
    assert {k: v for k, v in everything(db).items() if k != "inbox_files"} == before
    assert backup.taken == 0
    # Looked at again next time, as something may have changed, without piling up.
    check(api)
    assert [(w["filename"], w["reasons"]) for w in waiting(api)] == [(name, f["reasons"])]


def test_one_bad_file_does_not_hold_up_the_others(api, box):
    box.deliver(mail(HOME, ("bad.pdf", b"%PDF-1.4 broken"), ("good.pdf", hdfc())))
    box.deliver(mail(HOME, ("good2.pdf", sbi(name="MS. ASHA TESTER"))))
    assert [f["status"] for f in check(api)["files"]] == ["waiting", "saved", "saved"]
    assert [f["filename"] for f in check(api)["files"]] == ["bad.pdf"]      # the good one in that email is not read again


def test_statements_arriving_newest_first_are_all_saved(api, box, db):
    box.deliver(mail(HOME, ("q2.csv", Q2)))
    box.deliver(mail(HOME, ("q1.csv", Q1)))
    assert [f["status"] for f in check(api)["files"]] == ["saved", "saved"]
    assert units(db) == [30]


def test_an_old_statement_is_compared_with_the_units_held_then(api, box, db):
    box.deliver(mail(HOME, ("q1.csv", Q1), ("q2.csv", Q2)))
    check(api)
    box.deliver(mail(HOME, ("old.csv", Q1 + b"\n")))
    assert [f["status"] for f in check(api)["files"]] == ["matched"]


def test_waiting_file_is_saved_once_the_missing_statement_arrives(api, box, db):
    box.deliver(mail(HOME, ("q2.csv", Q2)))
    assert check(api)["files"][0]["status"] == "waiting"
    box.deliver(mail(HOME, ("q1.csv", Q1)))
    assert {f["status"] for f in check(api)["files"]} == {"saved"}
    assert units(db) == [30] and waiting(api) == []


def test_approving_saves_in_spite_of_the_doubt(api, box, db, backup):
    box.deliver(mail(HOME, ("fd.pdf", hdfc(maturity="2,99,746.00"))))
    check(api)
    [w] = waiting(api)
    r = api.post(f"/inbox/files/{w['id']}/approve")
    assert r.status_code == 200 and (r.json()["status"], r.json()["added"]) == ("saved", 1), r.text
    assert backup.taken == 1 and waiting(api) == [] and check(api)["files"] == []
    assert api.post(f"/inbox/files/{w['id']}/approve").status_code == 409


def test_approving_cannot_overcome_an_unreadable_file(api, box):
    box.deliver(mail(HOME, ("a.pdf", hdfc(kind="MONTHLY INCOME")), ("b.pdf", pdf("Electricity bill")), ("c.pdf", b"%PDF-1.4 broken")))
    check(api)
    assert [api.post(f"/inbox/files/{w['id']}/approve").status_code for w in waiting(api)] == [409] * 3
    assert len(waiting(api)) == 3


def test_approving_something_that_has_changed_since_shows_it_first(api, box, db):
    box.deliver(mail(HOME, ("fd.pdf", hdfc(maturity="2,99,746.00"))))
    check(api)
    [w] = waiting(api)
    box.deliver(mail(HOME, ("other.pdf", hdfc(principal="1,00,000.00", maturity="1,13,898.00", account="50300000000009"))))
    [_, other] = check(api)["files"]
    assert other["status"] == "saved"
    db.execute(Base.metadata.tables["fd_details"].update().values(principal_amount=25000000))      # now it could be this same FD
    db.execute(Base.metadata.tables["assets"].update().values(identifier=None))
    db.commit()
    r = api.post(f"/inbox/files/{w['id']}/approve")
    assert r.status_code == 409 and "changed" in r.text
    assert waiting(api)[0]["reasons"] != w["reasons"]
    assert api.post(f"/inbox/files/{w['id']}/approve").status_code == 200


def test_approving_can_say_whose_it_is(api, box, db, members):
    box.deliver(mail(HOME, ("fd.pdf", hdfc(pan="ZZZZZ9999Z"))))
    check(api)
    [w] = waiting(api)
    assert api.post(f"/inbox/files/{w['id']}/approve").status_code == 409
    assert api.post(f"/inbox/files/{w['id']}/approve?member_id=999").status_code == 422
    r = api.post(f"/inbox/files/{w['id']}/approve?member_id={members[1]}")
    assert (r.json()["status"], r.json()["member_id"]) == ("saved", members[1])


def test_dismissed_file_is_not_offered_again_even_from_another_email(api, box, db):
    bill = ("bill.pdf", pdf("Electricity bill"))
    box.deliver(mail(HOME, bill))
    check(api)
    [w] = waiting(api)
    before = holdings_count(db)
    assert api.post(f"/inbox/files/{w['id']}/dismiss").json()["status"] == "dismissed"
    box.deliver(mail(HOME, bill))
    assert [f["status"] for f in check(api)["files"]] == ["duplicate"]
    assert check(api)["files"] == [] and waiting(api) == [] and holdings_count(db) == before
    assert api.post("/inbox/files/999/dismiss").status_code == 404


def test_dry_run_reports_the_same_but_writes_nothing(api, box, db, backup):
    box.deliver(mail(HOME, ("q2.csv", Q2), ("bill.pdf", pdf("Electricity bill"))))
    box.deliver(mail(HOME, ("q1.csv", Q1), ("fd.pdf", hdfc()), ("fd2.pdf", hdfc() + b"\n")))
    box.deliver(mail("news@jobs.example", ("x.pdf", pdf("x"))))
    before = everything(db)
    dry = check(api, dry_run=True)
    assert everything(db) == before and backup.taken == 0
    assert dry["dry_run"] is True and dry["ignored"] == 1
    assert [f["status"] for f in dry["files"]] == ["saved", "waiting", "saved", "saved", "matched"]
    real = check(api)
    keep = ("filename", "status", "added", "matched", "reasons")
    assert [[f[k] for k in keep] for f in real["files"]] == [[f[k] for k in keep] for f in dry["files"]]


def test_two_checks_cannot_run_at_once(api, box):
    seen = []
    original = box.headers
    def headers(skip):
        seen.append(api.post("/inbox/check").status_code)
        return original(skip)
    box.headers = headers
    check(api)
    assert seen == [409]
    box.headers = original
    check(api)


def test_mailbox_failure_is_reported(api, box):
    box.error = "Could not reach Gmail."
    r = api.post("/inbox/check")
    assert r.status_code == 502 and "Could not reach Gmail" in r.text


def test_nothing_is_saved_when_the_backup_fails(api, box, db, backup):
    box.deliver(mail(HOME, ("fd.pdf", hdfc())))
    def fail():
        raise OSError("disk full")
    backup.take = fail
    before = everything(db)
    assert api.post("/inbox/check").status_code == 500
    assert everything(db) == before


@pytest.mark.parametrize("sent_from", ["Asha.Tester@gmail.com", "ashatester+fd@gmail.com", "ashatester@googlemail.com"])
def test_gmail_address_written_another_way_is_the_same_member(api, box, members, sent_from):
    """Gmail ignores dots and anything after a plus, and googlemail.com is gmail.com."""
    assert api.put("/inbox/settings", json={"member_addresses": {members[0]: ["ashatester@gmail.com"]}}).status_code == 200
    box.deliver(mail(sent_from, ("fd.pdf", hdfc(pan="")), signed_by=sent_from.split("@")[1]))
    [f] = check(api)["files"]
    assert (f["status"], f["member_id"]) == ("saved", members[0])


def test_other_addresses_are_not_merged(api, box, members):
    assert api.put("/inbox/settings", json={"member_addresses": {members[0]: ["asha.tester@home.example"]}}).status_code == 200
    box.deliver(mail("ashatester@home.example", ("fd.pdf", hdfc())))
    assert check(api)["files"] == []
