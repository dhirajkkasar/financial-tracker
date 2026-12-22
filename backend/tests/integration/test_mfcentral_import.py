"""MF Central's monthly statement: fund purchases once, whichever statement brings them."""
import pytest

from tests.integration.test_cdsl_import import CAMS_HEAD, cams, cams_as_text, rows, run  # noqa: F401  (fixture)
from tests.integration.test_inbox_check import FakeBackup, api, backup, box, check, everything, members  # noqa: F401  (fixtures)
from tests.mfcentral_pdfs import ALPHA, BETA, fund, mfcentral

HOME = "asha@home.example"
NAME = ALPHA[2]
OCT = fund(ALPHA, "0.000", [("09-Oct-2026", "Purchase", "999.95", "99.995")], "99.995")


def mfc(api, box, content):
    return run(api, box, content, sender=HOME)


def test_purchases_are_saved_once(api, box, db):
    f = mfc(api, box, mfcentral(OCT, fund(BETA, "0.000", [("14-Oct-2026", "Systematic Investment", "500.00", "50.000")], "50.000")))
    assert (f["status"], f["kind"], f["added"], f["reasons"]) == ("saved", "mfcentral", 2, [])
    assert rows(db) == [(NAME, "2026-10-09", "BUY", 99.995, -999.95, "mfc"),
                        ("Beta Liquid Fund - Direct Plan - IDCW", "2026-10-14", "SIP", 50.0, -500.0, "mfc")]
    assert mfc(api, box, mfcentral(OCT))["status"] == "matched"


def test_cams_dates_win_in_either_order(api, box, db):
    mfc(api, box, mfcentral(OCT))
    run(api, box, cams("07-Oct-2026 Purchase 999.95 99.995 10.0000 99.995", closing="99.995"), sender="donotreply@camsonline.com")
    assert rows(db) == [(NAME, "2026-10-07", "BUY", 99.995, -999.95, "cas")]
    assert mfc(api, box, mfcentral(OCT, start="02-Oct-2026"))["status"] == "matched"


def test_reinvested_dividend_with_stamp_duty_is_not_counted_twice(api, box, db):
    """CAMS leaves the stamp duty out of the amount; MF Central prints it gross."""
    run(api, box, cams("25-Oct-2026 IDCW Reinvestment @ Rs.150 per unit 2,078.45 0.595 3,491.7162 0.595", closing="0.595"),
        sender="donotreply@camsonline.com")
    f = mfc(api, box, mfcentral(fund(ALPHA, "0.000", [("25-Oct-2026", "Gross IDCW Reinvestment @ Rs.150 per unit (Income Distribution: Rs. 0.00; Capital Withdrawal: Rs. 2078.55)", "2,078.55", "0.595")], "0.595")))
    assert f["status"] == "matched", f["reasons"]
    assert [r[2:5] for r in rows(db)] == [("BUY", 0.595, -2078.45), ("DIVIDEND", None, 2078.45)]


@pytest.mark.parametrize("xirr", [False, True])
def test_half_yearly_statement_only_checks_the_units(api, box, db, xirr):
    mfc(api, box, mfcentral(OCT))
    assert mfc(api, box, mfcentral(OCT, half_yearly=True, xirr=xirr, start="01-Apr-2026", end="31-Oct-2026"))["status"] == "matched"
    f = mfc(api, box, mfcentral(fund(ALPHA, "", [], "", held="120.000"), half_yearly=True, xirr=xirr, start="01-Apr-2026", end="30-Nov-2026"))
    assert f["status"] == "waiting" and any("120" in r for r in f["reasons"])


@pytest.mark.parametrize("content, hint", [
    (mfcentral(fund(ALPHA, "0.000", [("09-Oct-2026", "Purchase", "999.95", "99.995")], "120.000")), "do not add up"),
    (mfcentral(fund(ALPHA, "0.000", [("09-Oct-2026", "Purchase", "999.95", "99.995")], "99.995", held="98.000")), "holdings list"),
    (mfcentral(OCT, extra_total=999), "total"),
    (mfcentral(fund(ALPHA, "0.000", [("09-Oct-2026", "Purchase", "999.95", "99.995"), ("12-Oct-2026", "Redemption", "(100.00)", "(10.000)")],
                    "89.995")), "not seen"),
])
def test_anything_doubtful_waits_and_saves_nothing(api, box, db, content, hint):
    before = {k: v for k, v in everything(db).items() if k != "inbox_files"}
    f = mfc(api, box, content)
    assert f["status"] == "waiting" and any(hint in r for r in f["reasons"]), f["reasons"]
    assert {k: v for k, v in everything(db).items() if k != "inbox_files"} == before
