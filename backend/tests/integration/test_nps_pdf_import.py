"""NPS statements as PDF: both layouts give the same holdings as the CSV."""
import pytest

from tests.factories import make_member
from tests.integration.test_nps_scheme_changes import holdings, load
from tests.inbox_fakes import pdf
from tests.nps_pdfs import C1, E1, E2_DIRECT, E2_POP, one_by_one, side_by_side

ROWS = [
    ("01-Jun-26", "Opening balance", [("", "0.0000", ""), ("", "0.0000", "")]),
    ("08-Jun-26", "By Arrear - Arrear Contribution", [("450.00", "10.0000", "45.0000"), ("90.00", "2.0000", "45.0000")]),
    ("08-Jun-26", "By Contribution for May,2026", [("900.00", "20.0000", "45.0000"), ("180.00", "4.0000", "45.0000")]),
    ("04-Jul-26", "Billing for Q1, 2026-2027", [("(4.50)", "(0.1000)", "45.0000"), ("(0.90)", "(0.0200)", "45.0000")]),
    ("31-Jul-26", "Closing Balance", [("", "29.9000", ""), ("", "5.9800", "")]),
]
SIDE = side_by_side([E1, C1], ROWS, summary=["29.9000", "5.9800"])
BLOCKS = [(s, [(day, words, *(cells[i][j] for j in (0, 2, 1))) for day, words, cells in ROWS]) for i, s in enumerate((E1, C1))]
CSV = "\n".join(["NPS Transaction Statement for Tier I Account", "", "Transaction Details", ""] + [
    line for s, rows in BLOCKS for line in [s, "Date,Description,Amount (in Rs),NAV,Units", *(
        f"{day[:7]}20{day[7:]},{words.replace('May,2026', 'May2026').replace('Q1, ', 'Q1 ')},{amount},{nav},{units}"
        for day, words, amount, nav, units in rows), ""]])


@pytest.fixture
def member(db):
    m = make_member(db); db.commit()
    return m.id


def preview(client, member, content, fmt="pdf"):
    return client.post(f"/import/preview-file?source=nps&format={fmt}&member_id={member}", files={"file": ("n.pdf", content)})


def commit(client, member, content):
    p = preview(client, member, content)
    assert p.status_code == 200, p.text
    r = client.post(f"/import/commit-file/{p.json()['preview_id']}?accept_risks=true").json()
    assert r["errors"] == []
    return p.json(), r


@pytest.mark.parametrize("content", [
    SIDE,
    side_by_side([E1, C1], ROWS, charges=True, split_at=2),
    one_by_one(*BLOCKS, summary=[(E1, "29.9000"), (C1, "5.9800")]),
    one_by_one(*BLOCKS, split=True),
], ids=["side by side", "side by side over two pages", "one by one", "one by one over pages"])
def test_each_layout_imports_like_the_csv(client, db, member, content):
    p, r = commit(client, member, content)
    assert (r["inserted"], p["warnings"]) == (6, [])
    assert [(h[1], h[3]) for h in holdings(db, member)] == [(E1, 29.9), (C1, 5.98)]
    rows = [(t["date"], t["txn_type"], t["units"], t["amount_inr"], t["notes"]) for t in p["transactions"] if t["asset_name"] == E1]
    assert rows == [("2026-06-08", "CONTRIBUTION", 10.0, -450.0, "Tier I | Jun 2026 | Arrear"),
                    ("2026-06-08", "CONTRIBUTION", 20.0, -900.0, "Tier I | May 2026"),
                    ("2026-07-04", "BILLING", 0.1, -4.5, "Tier I | Q1 2026-2027")]
    # The CSV of the same months, and the other layout, add nothing.
    assert load(client, member, CSV)[1]["inserted"] == 0
    assert commit(client, member, SIDE)[1]["inserted"] == 0


def test_pdf_after_the_csv_adds_nothing(client, member):
    assert load(client, member, CSV)[1]["inserted"] == 6
    p, r = commit(client, member, one_by_one(*BLOCKS))
    assert (p["new_count"], p["duplicate_count"], r["inserted"]) == (0, 6, 0)


def test_both_tiers_and_a_change_of_plan_in_one_file(client, db, member):
    out = ("11-Jul-26", "Scheme change as per Regulatory Guidelines (Dormancy)", "(450.00)", "45.0000", "(10.0000)")
    into = ("11-Jul-26", "Credit of units in Direct scheme Credit of units as per Regulatory Guidelines Dormancy", "450.00", "45.0450", "9.9900")
    first = ("01-Jul-26", "By Contribution for June,2026", "450.00", "45.0000", "10.0000")
    p, _ = commit(client, member, one_by_one(
        (E1, [("01-Jul-26", "Opening Balance", "", "", "0.0000"), first, ("31-Jul-26", "Closing Balance", "", "", "10.0000")]),
        (E2_POP, [("01-Jul-26", "Opening Balance", "", "", "0.0000"), first, out, ("31-Jul-26", "Closing Balance", "", "", "0.0000")]),
        (E2_DIRECT, [("01-Jul-26", "Opening Balance", "", "", "0.0000"), into, ("31-Jul-26", "Closing Balance", "", "", "9.9900")])))
    assert p["warnings"] == []
    assert {t["notes"].split(" | ")[0] for t in p["transactions"] if "TIER II " in t["asset_name"]} == {"Tier II"}
    assert [(h[1], h[3]) for h in holdings(db, member)] == [(E1, 10.0), (E2_DIRECT, 9.99)]


def test_scheme_whose_transactions_are_missing_is_a_warning(client, member):
    p = preview(client, member, one_by_one(BLOCKS[0], summary=[(E1, "29.9000"), (C1, "5.9800")])).json()
    assert len(p["warnings"]) == 1 and C1 in p["warnings"][0]
    p = preview(client, member, side_by_side([E1, C1], ROWS, summary=["29.9000", "6.9800"])).json()
    assert len(p["warnings"]) == 1 and C1 in p["warnings"][0]


def test_closed_scheme_left_out_of_the_transactions_is_fine(client, member):
    assert preview(client, member, one_by_one(BLOCKS[0], summary=[(E1, "29.9000"), (C1, "0.0000")])).json()["warnings"] == []


@pytest.mark.parametrize("content, hint", [
    (pdf("NPS TRANSACTION STATEMENT", "no tables"), "layout"),
    (b"%PDF-1.4 broken", "opened"),
    (pdf("NPS TRANSACTION STATEMENT", password="secret"), "password"),
])
def test_what_cannot_be_read_is_refused(client, member, content, hint):
    r = preview(client, member, content)
    assert r.status_code == 422 and hint in r.text
