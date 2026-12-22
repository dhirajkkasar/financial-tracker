"""The monthly CDSL statement: fund purchases once, whichever statement brings them, and demat units compared."""
from datetime import date

import pytest

from app.importers.cas_importer import CASImporter
from app.models.asset import AssetClass, AssetType
from app.repositories.unit_of_work import UnitOfWork
from tests import cas_text
from tests.cdsl_pdfs import ALPHA, BETA, cdsl, fund
from tests.inbox_fakes import mail
from tests.integration.test_inbox_check import FakeBackup, api, backup, box, check, everything, members  # noqa: F401  (fixtures)

SENDER, CAMS = "eCAS@cdslstatement.com", "donotreply@camsonline.com"
OCT = fund(ALPHA, "0", [("09-10-2026", "Purchase - via MFUTILITY 1765", "999.95", "99.995")], "99.995")
CAMS_HEAD = "ABCDG-Alpha Growth Fund - Direct Plan (Non-Demat) - ISIN: INF000A01011(Advisor: DIRECT) Registrar : CAMS"


@pytest.fixture(autouse=True)
def cams_as_text(monkeypatch):
    """A CAMS file here is a PDF whose lines are the statement text."""
    monkeypatch.setattr(CASImporter, "_extract_text", lambda self, b: _texts[b])


_texts = {}


def cams(*rows, closing, opening="0.000", nav_date="31-Oct-2026"):
    from tests.inbox_fakes import pdf
    text = cas_text.statement(cas_text.fund(rows, scheme=CAMS_HEAD, opening=opening, closing=closing, nav_date=nav_date))
    content = pdf(*filter(None, text.split("\n")))
    _texts[content] = text
    return content


C7 = "07-Oct-2026 Purchase 999.95 99.995 10.0000 99.995"


def run(api, box, content, sender=SENDER):
    box.deliver(mail(sender, ("s.pdf", content)))
    return check(api)["files"][-1]


def rows(db, kind=AssetType.MF):
    db.expire_all()
    uow = UnitOfWork(db)
    return sorted((a.name, str(t.date), t.type.value, t.units, t.amount_inr / 100, t.txn_id.split("_")[0])
                  for a in uow.assets.list(asset_type=kind, active=None) for t in uow.transactions.list_by_asset(a.id))


NAME = "Alpha Growth Fund - Direct Plan"
FROM_CDSL = (NAME, "2026-10-09", "BUY", 99.995, -999.95, "cdsl")
FROM_CAMS = (NAME, "2026-10-07", "BUY", 99.995, -999.95, "cas")


@pytest.mark.parametrize("split", [False, True])
def test_purchases_are_saved_and_a_second_copy_adds_nothing(api, box, db, split):
    sip = fund(BETA, "0", [("14-10-2026", "Purchase Systematic Instalment No - 7/70", "500", "50.000")], "50.000", folio="77/0")
    f = run(api, box, cdsl(OCT, sip, split=split))
    assert (f["status"], f["kind"], f["added"], f["reasons"]) == ("saved", "cdsl", 2, [])
    assert rows(db) == [FROM_CDSL, ("Beta Index Fund - Direct Plan", "2026-10-14", "SIP", 50.0, -500.0, "cdsl")]
    assert run(api, box, cdsl(OCT, sip, split=not split))["status"] == "matched"


def test_cams_after_cdsl_corrects_the_date_in_place(api, box, db):
    run(api, box, cdsl(OCT))
    f = run(api, box, cams(C7, closing="99.995"), CAMS)
    assert (f["status"], f["added"], f["reasons"]) == ("saved", 0, [])
    assert rows(db) == [FROM_CAMS]
    assert api.post(f"/import/batches/{f['batch_id']}/undo").status_code == 200
    assert rows(db) == [FROM_CDSL]


def test_cdsl_after_cams_adds_nothing(api, box, db):
    run(api, box, cams(C7, closing="99.995"), CAMS)
    f = run(api, box, cdsl(OCT))
    assert (f["status"], f["added"], f["matched"]) == ("matched", 0, 1)
    assert rows(db) == [FROM_CAMS]


def test_equal_purchases_stay_two(api, box, db):
    twice = cdsl(fund(ALPHA, "0", [("09-10-2026", "Purchase", "999.95", "99.995")] * 2, "199.990"))
    assert run(api, box, twice)["added"] == 2
    run(api, box, cams(C7, C7.replace(" 99.995", " 199.990").replace("199.990 10", "99.995 10"), closing="199.990"), CAMS)
    assert rows(db) == [FROM_CAMS] * 2
    assert run(api, box, twice + b"\n")["added"] == 0
    assert rows(db) == [FROM_CAMS] * 2


@pytest.mark.parametrize("day, added", [("16-10-2026", 0), ("17-10-2026", 1)])
def test_dates_match_up_to_seven_days_apart(api, box, db, day, added):
    run(api, box, cams(C7.replace("07-Oct", "09-Oct"), closing="99.995"), CAMS)
    units = f"{99.995 * (1 + added):.3f}"
    f = run(api, box, cdsl(fund(ALPHA, f"{99.995 * added:.3f}", [(day, "Purchase", "999.95", "99.995")], units)))
    assert (f["added"], f["reasons"]) == (added, [])


def test_two_equally_near_purchases_are_not_guessed_between(api, box, db):
    run(api, box, cams(C7, C7.replace("07-Oct", "11-Oct").replace("10.0000 99.995", "10.0000 199.990"), closing="199.990"), CAMS)
    f = run(api, box, cdsl(fund(ALPHA, "99.995", [("09-10-2026", "Purchase", "999.95", "99.995")], "199.990")))
    assert f["status"] == "waiting" and "more than one" in f["reasons"][0]


def test_purchase_that_cdsl_puts_in_the_next_month_is_not_a_difference(api, box, db):
    run(api, box, cams(C7.replace("07-Oct", "30-Oct"), closing="99.995"), CAMS)
    f = run(api, box, cdsl(fund(BETA, "0", [("09-10-2026", "Purchase", "10", "1.000")], "1.000"), fund(ALPHA, "0", [], "0")))
    assert (f["status"], f["reasons"]) == ("saved", [])


def test_missing_month_asks_for_a_cams_statement_with_dates(api, box, db):
    run(api, box, cdsl(OCT))
    dec = cdsl(fund(ALPHA, "150.000", [("09-12-2026", "Purchase", "100", "10.000")], "160.000"), start="01-12-2026", end="31-12-2026")
    f = run(api, box, dec)
    assert f["status"] == "waiting" and "CAMS statement from 01 Nov 2026 to 31 Dec 2026" in f["reasons"][-1]
    box.deliver(mail(SENDER, ("nov.pdf", cdsl(fund(ALPHA, "99.995", [("09-11-2026", "Purchase", "500.05", "50.005")], "150.000"), start="01-11-2026", end="30-11-2026"))))
    assert {f["status"] for f in check(api)["files"]} == {"saved"}


@pytest.mark.parametrize("content, hint", [
    (cdsl(fund(ALPHA, "0", [("09-10-2026", "Purchase", "999.95", "99.995")], "120.000")), "do not add up"),
    (cdsl(fund(ALPHA, "0", [("09-10-2026", "Purchase", "999.95", "99.995")], "99.995", held="98.000")), "holdings list"),
    (cdsl(OCT, drop_total=True), "total"),
    (cdsl(fund(ALPHA, "0", [("09-10-2026", "Purchase", "999.95", "99.995"), ("12-10-2026", "Redemption", "-100", "-10.000")], "89.995")), "not seen"),
    (cdsl(fund(ALPHA, "0", [("09-10-2026", "Switch In - From Beta", "999.95", "99.995")], "99.995")), "not seen"),
    (cdsl(fund(ALPHA, "0", [("09-10-2026", "Purchase", "999.95", "99.995", "12.5", "0")], "99.995")), "not seen"),
    (cdsl(), "layout"),
])
def test_anything_doubtful_waits_and_saves_nothing(api, box, db, content, hint):
    before = {k: v for k, v in everything(db).items() if k != "inbox_files"}
    f = run(api, box, content)
    assert f["status"] == "waiting" and any(hint in r for r in f["reasons"]), f["reasons"]
    assert {k: v for k, v in everything(db).items() if k != "inbox_files"} == before


def test_approved_redemption_reduces_the_holding(api, box, db):
    f = run(api, box, cdsl(fund(ALPHA, "0", [("09-10-2026", "Purchase", "999.95", "99.995"), ("12-10-2026", "Redemption", "100", "10.000")], "89.995")))
    assert api.post(f"/inbox/files/{f['id']}/approve").status_code == 200
    assert rows(db)[1][1:5] == ("2026-10-12", "REDEMPTION", 10.0, 100.0)


def hold(db, member, name, isin, units, kind=AssetType.STOCK_IN, day=date(2025, 1, 6)):
    with UnitOfWork(db) as uow:
        a = uow.assets.create(name=name, identifier=isin, asset_type=kind, asset_class=AssetClass.EQUITY, currency="INR", is_active=True, member_id=member)
        uow.transactions.create(txn_id=f"t_{name}", asset_id=a.id, type="BUY", date=day, units=units, price_per_unit=10, amount_inr=-1000, charges_inr=0)


def test_demat_units_are_compared_but_never_imported(api, box, db, members):
    me, ravi = members
    hold(db, me, "SAME", "INE000A01010", 10.0)
    hold(db, me, "SPLITCO", "INE000B01018", 5.0)              # new ISIN after a change of face value
    hold(db, me, "LATE", "INE000C01016", 7.0, day=date(2026, 10, 30))        # bought, not yet in the demat account
    hold(db, me, "GOLDX", "INF000G01015", 500.0, AssetType.GOLD)
    hold(db, me, "GONE", "INE000D01014", 3.0)
    hold(db, me, "Bangles", "Gold22k", 20.0, AssetType.GOLD)
    hold(db, ravi, "THEIRS", "INE000F01019", 9.0)
    before = rows(db, AssetType.STOCK_IN)
    f = run(api, box, cdsl(OCT, demat=[("INE000A01010", "SAME LTD", "10.000"), ("INE000B01026", "SPLITCO LTD NEW", "5.000"),
                                       ("INF000G01015", "GOLD ETF", "710.000"), ("INE000E01012", "NEWCO LTD", "4.000")]))
    assert (f["status"], f["added"]) == ("saved", 1)         # the funds are not held up by the shares
    assert len(f["reasons"]) == 3
    for hint in ("GOLDX: 710 in the demat account, 500 in the tracker", "NEWCO LTD (INE000E01012): 4 in the demat account, none", "GONE: none in the demat account, 3"):
        assert any(hint in r for r in f["reasons"]), f["reasons"]
    assert rows(db, AssetType.STOCK_IN) == before
