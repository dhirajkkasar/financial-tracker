"""Fidelity and IBKR files without typed rates: SBI's rate, the ticker, and lots that shrink."""
import json
from datetime import date, timedelta

import pytest

from app.models.asset import Asset
from app.models.transaction import Transaction
from app.services.foreign_market_data import ForeignMarketData
from tests.integration.test_ibkr_imports import ROW_BUY, _csv
from tests.integration.test_inbox_check import FakeBackup, api, backup, box, check, members  # noqa: F401
from tests.inbox_fakes import mail

HOME = "asha@home.example"
TODAY = date.today()
OPEN = "Date acquired,Quantity,Cost basis,Cost basis/share,Value,Gain/loss,Share source\n"
CLOSED = 'Date acquired,Quantity,<span style="a, b">Date sold or transferred</span>,Proceeds,Cost basis,Gain/loss,Term\n'


@pytest.fixture
def rates(monkeypatch):
    """80 plus the month number, on every day since 2024."""
    table = {}
    day = date(2024, 1, 1)
    while day <= TODAY:
        table[day] = 80.0 + day.month
        day += timedelta(days=1)
    monkeypatch.setattr(ForeignMarketData, "usd_rates", lambda self: table)
    return table


def open_lots(*lots):
    return (OPEN + "".join(f"{d},{q}.0000,{q * 100}.00,100.00,1.00,1.00,{src}\n" for d, q, src in lots)).encode()


def closed_lots(*lots):
    return (CLOSED + "".join(f"{a},{q}.0000,{s:%b/%d/%Y},{q * 120}.00,{q * 100}.00,1.00,LONG\n" for a, q, s in lots)).encode()


MARCH, JUNE = ("Mar-10-2025", 40, "RS"), ("Jun-20-2025", 25, "RS")


def rows(db):
    db.expire_all()
    return db.query(Transaction).order_by(Transaction.date, Transaction.id).all()


def held(db):
    return sum(t.units * (-1 if t.type.value == "SELL" else 1) for t in rows(db))


def upload(client, source, content, inputs=None):
    return client.post(f"/import/preview-file?source={source}&format=csv", files={"file": ("a.csv", content)},
                       data={"user_inputs": json.dumps(inputs)} if inputs else {})


def start(api, box, *lots):
    box.deliver(mail(HOME, ("open.csv", open_lots(*lots)), subject="Fidelity ACME open lots"))
    [f] = check(api)["files"]
    assert "ACME is not held yet" in f["reasons"][0]
    assert api.post(f"/inbox/files/{f['id']}/approve").status_code == 200


# ── rates ──────────────────────────────────────────────────────────────────

def test_rate_is_the_last_one_published_in_the_month_before(client, rates, db):
    for day in (date(2026, 4, 30), date(2026, 4, 29)):
        del rates[day]
    rates[date(2026, 4, 28)] = 93.21
    body = upload(client, "ibkr", _csv(ROW_BUY)).json()            # 22 May 2026
    assert "28 Apr 2026: 93.21" in " ".join(body["notes"])
    client.post(f"/import/commit-file/{body['preview_id']}?accept_risks=true")
    [t] = rows(db)
    assert t.forex_rate == 93.21 and t.amount_inr == -round((1550 + 0.34477225) * 93.21 * 100)


def test_typed_rate_wins(client, rates, db):
    body = upload(client, "ibkr", _csv(ROW_BUY), {"2026-05": 86.0}).json()
    client.post(f"/import/commit-file/{body['preview_id']}?accept_risks=true")
    assert rows(db)[0].forex_rate == 86.0 and body["notes"] == []


@pytest.mark.parametrize("gone", [
    lambda d: d.year == 2026 and d.month == 4,                       # nothing in the month
    lambda d: d.year == 2026 and d.month == 4 and d.day > 12,        # the archive stopped halfway
    lambda d: d > date(2026, 4, 29),                                 # the month may not be over
])
def test_missing_rate_is_never_guessed(client, rates, gone):
    for day in [d for d in rates if gone(d)]:
        del rates[day]
    r = upload(client, "ibkr", _csv(ROW_BUY))
    assert r.status_code == 422 and "April 2026" in r.text


def test_unreachable_archive_makes_the_email_wait(api, box, db):
    box.deliver(mail(HOME, ("t.csv", _csv(ROW_BUY))))
    [f] = check(api)["files"]
    assert f["status"] == "waiting" and "Could not fetch the SBI exchange rates" in f["reasons"][0]
    assert rows(db) == []


def test_ibkr_email_is_saved_without_questions(api, box, db, rates):
    box.deliver(mail(HOME, ("t.csv", _csv(ROW_BUY))))
    [f] = check(api)["files"]
    assert f["status"] == "saved" and rows(db)[0].forex_rate == 84.0


# ── ticker ─────────────────────────────────────────────────────────────────

def test_ticker_comes_from_what_is_held_unless_the_subject_names_another(api, box, db, rates):
    start(api, box, MARCH)
    box.deliver(mail(HOME, ("open.csv", open_lots(MARCH, JUNE)), subject="Fw: lots CSV"))
    assert check(api)["files"][0]["status"] == "saved"
    box.deliver(mail(HOME, ("open.csv", open_lots(JUNE)), subject="ZZZZ open lots"))
    [f] = check(api)["files"]
    assert f["status"] == "waiting" and "ZZZZ is not held yet" in f["reasons"][0]
    assert db.query(Asset).filter(Asset.identifier == "ZZZZ").count() == 0


def test_unknown_ticker_is_asked_for(api, box, rates):
    box.deliver(mail(HOME, ("open.csv", open_lots(MARCH)), subject="open lots"))
    assert "ticker in the subject" in check(api)["files"][0]["reasons"][0]


# ── lots that shrink ───────────────────────────────────────────────────────

@pytest.mark.parametrize("left", [[("Mar-10-2025", 30, "RS"), JUNE], [JUNE]])
def test_smaller_lot_needs_its_sale_in_either_order(api, box, db, rates, left):
    start(api, box, MARCH, JUNE)
    sold = 65 - sum(q for _, q, _ in left)
    box.deliver(mail(HOME, ("open.csv", open_lots(*left)), subject="lots"))
    [f] = check(api)["files"]
    assert f["status"] == "waiting" and "closed lots file" in f["reasons"][0] and held(db) == 65
    box.deliver(mail(HOME, ("closed.csv", closed_lots(("Mar/10/2025", sold, TODAY))), subject="lots"))
    assert {f["filename"]: f["status"] for f in check(api)["files"]} == {"open.csv": "saved", "closed.csv": "saved"}
    assert held(db) == 65 - sold
    assert {t.type.value for t in rows(db)} == {"VEST", "SELL"}      # the closed file does not say, the tracker knows


def test_sale_of_another_size_does_not_explain_it(api, box, db, rates):
    start(api, box, MARCH)
    box.deliver(mail(HOME, ("closed.csv", closed_lots(("Mar/10/2025", 5, TODAY))), ("open.csv", open_lots(("Mar-10-2025", 30, "RS"))),
                     subject="lots"))
    assert {f["filename"]: f["status"] for f in check(api)["files"]} == {"closed.csv": "saved", "open.csv": "waiting"}


def test_another_members_lots_are_never_removed(api, box, db, rates, members):
    start(api, box, MARCH)
    r = api.post(f"/import/preview-file?source=fidelity_open&format=csv&member_id={members[1]}",
                 files={"file": ("a.csv", open_lots(JUNE))}, data={"user_inputs": json.dumps({"ticker": "ACME"})})
    api.post(f"/import/commit-file/{r.json()['preview_id']}?accept_risks=true")
    assert held(db) == 65


def test_each_sale_keeps_its_own_cost(client, db):
    """Two sales from one vest, imported a year apart at different rates: neither changes the other's gain."""
    from app.engine.lot_helper import LotHelper
    for sold, rate in ((date(2025, 6, 10), 80.0), (date(2026, 6, 10), 90.0)):
        months = {"2025-03": rate, f"{sold:%Y-%m}": rate}
        body = upload(client, "fidelity_closed", closed_lots(("Mar/10/2025", 5, sold)), {"ticker": "ACME", "exchange_rates": months}).json()
        client.post(f"/import/commit-file/{body['preview_id']}?accept_risks=true")
    helper = LotHelper(stcg_days=730)
    gains = [round(m["realised_gain_inr"]) for m in helper.match(*helper.build_lots_sells(rows(db)))]
    assert gains == [5 * 20 * 80, 5 * 20 * 90]
