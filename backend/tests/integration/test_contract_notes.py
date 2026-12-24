"""Contract notes from the mailbox, next to the tradebook."""
import pytest

from app.models.transaction import Transaction
from tests.contract_notes import note, trade
from tests.inbox_fakes import mail
from tests.integration.test_import_batches import offline  # noqa: F401  (autouse)
from tests.integration.test_import_batches import trades as tradebook
from tests.integration.test_inbox_check import api, backup, box, check, members  # noqa: F401  (fixtures)

ZERODHA = "no-reply-contract-notes@reportsmailer.zerodha.net"
ACME = "INE000A01011"
BUY = trade("2001", "ACME", ACME, "B", 10, 100)
PAN = "ABCDE1234F"
ROW = ("ACME", ACME, "2026-12-22", "buy", 10, 100, "2001")


def units(db):
    db.expire_all()
    return sorted(t.units for t in db.query(Transaction))


def deliver(box, *files, sender=ZERODHA, **kw):
    box.deliver(mail(sender, *files, **kw))


def test_note_sent_by_zerodha_is_saved(api, box, db, members):
    deliver(box, ("n.pdf", note(BUY, password=PAN)))
    [f] = check(api)["files"]
    assert (f["status"], f["kind"], f["member_id"], f["added"], f["reasons"]) == ("saved", "zerodha", members[0], 1, [])


@pytest.mark.parametrize("signed_by", ["", "zerodha.example"])
def test_note_not_signed_by_zerodha_is_ignored(api, box, signed_by):
    deliver(box, ("n.pdf", note(BUY, password=PAN)), signed_by=signed_by)
    assert check(api)["files"] == []


@pytest.mark.parametrize("note_first", [True, False])
def test_note_and_tradebook_never_double(api, box, db, note_first):
    files = [("n.pdf", note(BUY)), ("t.csv", tradebook(ROW).encode())]
    for f in files if note_first else files[::-1]:
        deliver(box, f, sender="asha@home.example")
        last = check(api)["files"][0]
    assert last["status"] == "matched" and units(db) == [10]


@pytest.mark.parametrize("note_first", [True, False])
def test_same_trade_under_another_number_waits(api, box, db, note_first):
    files = [("n.pdf", note(BUY)), ("t.csv", tradebook((*ROW[:6], "777")).encode())]
    for f in files if note_first else files[::-1]:
        deliver(box, f, sender="asha@home.example")
        last = check(api)["files"][0]
    assert last["status"] == "waiting" and "another number" in last["reasons"][0] and units(db) == [10]


def test_equal_fills_of_one_day_are_not_taken_for_each_other(api, box, db):
    """An order filled in equal parts, one of them already stored."""
    deliver(box, ("t.csv", tradebook(ROW).encode()), sender="asha@home.example")
    check(api)
    deliver(box, ("n.pdf", note(BUY, {**BUY, "number": "2002"})))
    [f] = check(api)["files"]
    assert (f["status"], f["added"], f["matched"]) == ("saved", 1, 1) and units(db) == [10, 10]


def test_note_with_a_doubt_waits(api, box, db):
    deliver(box, ("n.pdf", note(BUY, {**BUY, "number": "2", "side": "S"})))
    [f] = check(api)["files"]
    assert f["status"] == "waiting" and "same day" in f["reasons"][0] and units(db) == []


def test_note_of_another_broker_waits_as_not_supported(api, box):
    deliver(box, ("n.pdf", note(BUY, broker="Some Other Broking Limited")), sender="asha@home.example")
    [f] = check(api)["files"]
    assert (f["status"], f["kind"], f["reasons"]) == ("waiting", "contract_note", ["format not supported yet"])
