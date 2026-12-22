"""Paasa: each "order executed" email is a trade; the weekly snapshot is compared, never imported."""
from datetime import date

import pytest

from app.models.transaction import Transaction
from tests.inbox_fakes import mail
from tests.integration.test_inbox_check import FakeBackup, api, backup, box, check, members  # noqa: F401
from tests.integration.test_sbi_rates_import import rates  # noqa: F401
from tests.paasa_mails import order, snapshot

HOME = "asha@home.example"
NVDA = dict(ticker="NVDA", name="NVIDIA Corporation", avg="202.00", amount="202.00", fee="1.00", filled="12 Jun 2026 12:16 am")


def trades(db):
    db.expire_all()
    return [(t.asset.identifier, t.type.value, t.date, t.units, t.amount_inr) for t in db.query(Transaction).order_by(Transaction.date)]


def test_forwarded_order_emails_are_trades_on_the_us_date_at_the_sbi_rate(api, box, db, rates):
    box.deliver(mail(HOME, order(), order(**NVDA), subject="paasa orders"))
    files = check(api)["files"]
    assert [f["status"] for f in files] == ["saved", "saved"]
    # filled 00:23 IST on 11 Jun = 10 Jun in New York; SBI rate of May = 85; the fee is part of the cost
    assert trades(db) == [("VOO", "BUY", date(2026, 6, 10), 1.0, round(-(669.00 + 0.35) * 85 * 100)),
                          ("NVDA", "BUY", date(2026, 6, 11), 1.0, round(-(202.00 + 1.00) * 85 * 100))]


def test_order_sent_by_paasa_itself_is_trusted_and_belongs_to_the_addressee(api, box, db, rates):
    box.deliver(order())
    [f] = check(api)["files"]
    assert f["status"] == "saved" and f["member_id"] is not None


def test_the_same_order_twice_is_one_trade(api, box, db, rates):
    box.deliver(order())
    box.deliver(mail(HOME, order(), subject="paasa orders"))
    statuses = [f["status"] for f in check(api)["files"]]
    assert len(trades(db)) == 1 and statuses[0] == "saved" and statuses[1] in ("duplicate", "matched")


def test_a_sale(api, box, db, rates):
    box.deliver(order(shares="2", amount="1338.00"))
    box.deliver(order(side="SELL", amount="700.00", avg="700.00", fee="0.50", filled="20 Aug 2026 9:30 pm"))
    check(api)
    sale = trades(db)[-1]
    assert sale == ("VOO", "SELL", date(2026, 8, 20), 1.0, round((700.00 - 0.50) * 87 * 100))


def test_snapshot_that_agrees_is_matched_without_notes(api, box, db, rates):
    box.deliver(mail(HOME, order(), order(**NVDA), subject="paasa orders"))
    check(api)
    box.deliver(mail(HOME, ("snap.pdf", snapshot(("Vanguard S&P 500 ETF", "VOO", "1.0000"), ("NVIDIA Corporation", "NVDA", "1.0000"))),
                     subject="Weekly Portfolio Snapshot"))
    [f] = check(api)["files"]
    assert f["status"] == "matched" and f["reasons"] == []


def test_snapshot_shows_a_missed_order_email(api, box, db, rates):
    box.deliver(mail(HOME, order(), subject="paasa orders"))
    check(api)
    box.deliver(mail(HOME, ("snap.pdf", snapshot(("Vanguard S&P 500 ETF", "VOO", "1.0000"), ("NVIDIA Corporation", "NVDA", "1.0000"))),
                     subject="Weekly Portfolio Snapshot"))
    [f] = check(api)["files"]
    assert f["status"] == "waiting"
    assert f["reasons"] == ["NVDA: 1 in the Paasa account, none from Paasa orders in the tracker, on 19 Dec 2026. "
                            "Forward the missing order emails."]
    assert len(trades(db)) == 1
    box.deliver(mail(HOME, order(**NVDA), subject="paasa orders"))      # the missing email arrives
    assert {f["kind"]: f["status"] for f in check(api)["files"]} == {"paasa_order": "saved", "paasa": "matched"}


def test_snapshot_read_before_the_orders_of_the_same_check_waits_for_them(api, box, db, rates):
    box.deliver(mail(HOME, ("snap.pdf", snapshot(("Vanguard S&P 500 ETF", "VOO", "1.0000"))), subject="Weekly Portfolio Snapshot"))
    box.deliver(mail(HOME, order(), subject="paasa orders"))
    statuses = {f["kind"]: (f["status"], f["reasons"]) for f in check(api)["files"]}
    assert statuses["paasa"] == ("matched", [])
