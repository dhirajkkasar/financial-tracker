"""Auto-fill repeats the latest contribution a passbook confirmed, also in months it had filled with an older amount."""
from datetime import date
from uuid import uuid4

import pytest

from app.models.asset import Asset
from app.models.transaction import Transaction
from app.services.epf_auto_contrib_service import EPFAutoContribService
from tests.epf_passbooks import MEMBER, passbook
from tests.integration.test_epf_inbox import RAISED, ROW, send
from tests.integration.test_inbox_check import api, backup, box, check, members  # noqa: F401

NOTES = ("Employee Share", "Employer Share", "Pension Contribution (EPS)")


def fill(db, today):
    done = EPFAutoContribService(db).backfill_missing_contributions(today=today)
    db.rollback()
    return done


def month(db, year, number):
    db.expire_all()
    found = [t for t in db.query(Transaction) if (t.date.year, t.date.month) == (year, number) and t.type.value == "CONTRIBUTION"]
    assert len(found) == len({t.notes for t in found})
    return tuple(-next((t.amount_inr for t in found if t.notes == n), 0) // 100 for n in NOTES)


def test_months_filled_before_a_raise_take_the_raised_amount(api, box, db):
    send(box, ("a.pdf", passbook(2025, (0, 0, 0), [ROW] * 3)))
    check(api)
    fill(db, date(2025, 11, 5))
    assert month(db, 2025, 10) == ROW
    raised_pension = (30_000, 28_000, 2_000)
    send(box, ("b.pdf", passbook(2025, (0, 0, 0), [ROW] * 3 + [RAISED, raised_pension])))
    assert check(api)["files"][0]["status"] == "saved"
    fill(db, date(2025, 12, 5))
    assert [month(db, 2025, m) for m in range(6, 13)] == [ROW, RAISED, *[raised_pension] * 4, (0, 0, 0)]
    before = [(t.id, t.txn_id) for t in db.query(Transaction)]
    assert fill(db, date(2025, 12, 6))["months_inserted"] == 0
    assert [(t.id, t.txn_id) for t in db.query(Transaction)] == before


def test_an_older_passbook_does_not_bring_the_old_amount_back(api, box, db):
    send(box, ("b.pdf", passbook(2025, (0, 0, 0), [ROW] * 3 + [RAISED])))
    check(api)
    fill(db, date(2025, 10, 5))
    send(box, ("a.pdf", passbook(2025, (0, 0, 0), [ROW] * 3)))
    assert check(api)["files"][0]["status"] == "matched"
    fill(db, date(2025, 10, 6))
    assert month(db, 2025, 7) == month(db, 2025, 9) == RAISED


def test_rows_from_a_passbook_are_never_taken_for_estimates(api, box, db):
    """Stored before imports were recorded, so no batch says they are confirmed."""
    send(box, ("b.pdf", passbook(2025, (0, 0, 0), [ROW] * 3)))
    check(api)
    asset = db.query(Asset).filter(Asset.identifier == MEMBER).one()
    for note, amount in zip(NOTES, RAISED):
        db.add(Transaction(asset_id=asset.id, txn_id=f"epf_old_{note}", type="CONTRIBUTION", date=date(2025, 7, 31),
                           amount_inr=-amount * 100, notes=note, lot_id=str(uuid4())))
    db.commit()
    fill(db, date(2025, 9, 5))
    assert month(db, 2025, 7) == month(db, 2025, 8) == RAISED


@pytest.mark.parametrize("enabled, filled", [("1", True), ("0", False)])
def test_the_daily_job_fills_the_month(client, db, monkeypatch, enabled, filled):
    from app.api import dependencies
    monkeypatch.setenv("EPF_AUTOFILL_ON_STARTUP", enabled)
    calls = []
    monkeypatch.setattr(dependencies.EPFAutoContribService, "backfill_missing_contributions", lambda self: calls.append(1))
    monkeypatch.setattr(dependencies.PriceService, "refresh_all", lambda self: None)
    dependencies._scheduler(db, lambda: None).run("prices")
    assert bool(calls) is filled
