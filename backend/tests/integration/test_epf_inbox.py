"""EPF passbooks from the mailbox: compared with the tracker, and never saved twice."""
from datetime import date

import pytest

from app.models.asset import Asset, AssetClass, AssetType
from app.models.transaction import Transaction, TransactionType
from tests.epf_passbooks import MEMBER, passbook
from tests.inbox_fakes import mail
from tests.integration.test_inbox_check import HOME, api, backup, box, check, members  # noqa: F401

ROW, RAISED = (24_000, 22_750, 1_250), (30_000, 28_750, 1_250)
Y2025 = passbook(2025, (0, 0, 0), [ROW] * 12, (9_000, 8_000, 0), unlisted=300)
Y2026 = passbook(2026, (296_700, 281_000, 15_000), [ROW] + [RAISED] * 4)


def send(box, *files):
    box.deliver(mail(HOME, *files))


def value(api, db):
    asset = db.query(Asset).filter(Asset.asset_type == AssetType.EPF).one()
    r = api.get(f"/assets/{asset.id}/returns").json()
    return r["current_value"], r["pension_contributed"]


def test_both_years_are_saved_whatever_their_order_and_reach_the_passbook(api, box, db):
    send(box, ("2026.pdf", Y2026), ("2025.pdf", Y2025))
    assert {f["status"] for f in check(api)["files"]} == {"saved"}
    db.expire_all()
    assert value(api, db) == (440_700 + 418_750, 21_250)


def test_a_year_whose_earlier_years_are_missing_waits(api, box, db):
    send(box, ("2026.pdf", Y2026))
    f = check(api)["files"][0]
    assert f["status"] == "waiting" and "earlier" in " ".join(f["reasons"])
    assert db.query(Transaction).count() == 0


def test_auto_filled_months_are_corrected_and_not_added_to(api, box, db, members):
    send(box, ("2025.pdf", Y2025))
    check(api)
    db.expire_all()
    asset = db.query(Asset).filter(Asset.identifier == MEMBER).one()
    for month, last in ((4, 30), (5, 31), (6, 30)):
        for notes, amount in zip(("Employee Share", "Employer Share", "Pension Contribution (EPS)"), ROW):
            db.add(Transaction(asset_id=asset.id, txn_id=f"epf_fill_{month}_{notes}", type=TransactionType.CONTRIBUTION,
                               date=date(2026, month, last), amount_inr=-amount * 100, notes=notes))
    db.commit()
    send(box, ("2026.pdf", Y2026))
    assert check(api)["files"][0]["status"] == "saved"
    db.expire_all()
    assert db.query(Transaction).filter(Transaction.date > date(2026, 3, 31)).count() == 15
    assert value(api, db) == (440_700 + 418_750, 21_250)
    send(box, ("again.pdf", passbook(2026, (296_700, 281_000, 15_000), [ROW] + [RAISED] * 4, middle=["another printing"])))
    assert check(api)["files"][0]["status"] == "matched"


def rows(db):
    db.expire_all()
    return sorted((t.txn_id, t.date, t.amount_inr) for t in db.query(Transaction))


def test_the_same_passbooks_again_change_nothing(api, box, db):
    before_interest = passbook(2025, (0, 0, 0), [ROW] * 12)
    send(box, ("a.pdf", before_interest))
    assert check(api)["files"][0]["status"] == "saved"
    send(box, ("2025.pdf", Y2025), ("2026.pdf", Y2026))
    assert {f["status"] for f in check(api)["files"]} == {"saved"}
    stored = rows(db)
    for content in (before_interest, Y2025, Y2026):         # the first was printed before the interest was credited
        done = preview_and_commit(api, content)
        assert (done["inserted"], done["errors"]) == (0, [])
    send(box, *((f"{i}.pdf", passbook(*args, middle=["another printing"])) for i, args in enumerate((
        (2025, (0, 0, 0), [ROW] * 12), (2025, (0, 0, 0), [ROW] * 12, (9_000, 8_000, 0), [296_700, 281_000, 15_000]),
        (2026, (296_700, 281_000, 15_000), [ROW] + [RAISED] * 4)))))
    assert {f["status"] for f in check(api)["files"]} == {"matched"}
    assert rows(db) == stored


def preview_and_commit(api, content):
    """By hand, without accepting any risk: a passbook that is stored already must raise none."""
    preview = api.post("/import/preview-file?source=epf&format=pdf", files={"file": ("p.pdf", content, "application/pdf")})
    assert preview.status_code == 200, preview.text
    done = api.post(f"/import/commit-file/{preview.json()['preview_id']}")
    assert done.status_code == 200, done.text
    return done.json()
