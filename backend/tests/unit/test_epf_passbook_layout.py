"""EPFO's 2026 passbook layout: a contribution takes three lines, and the due month is written YYYYMM."""
from collections import Counter
from datetime import date

import pytest

from app.importers.epf_pdf_importer import EPFPDFImporter, _sha256_id
from tests.epf_passbooks import MEMBER, passbook
from tests.inbox_fakes import pdf

ROW = (24_000, 22_750, 1_250)


def read(*args, **kw):
    return EPFPDFImporter().parse(passbook(*args, **kw))


def test_contributions_are_contributions_and_not_transfers():
    r = read(2025, (100_000, 90_000, 5_000), [ROW] * 12, (9_000, 8_000, 0))
    assert not r.errors and not r.warnings
    assert Counter(t.notes for t in r.transactions) == {
        "Employee Share": 12, "Employer Share": 12, "Pension Contribution (EPS)": 12,
        "Employee Interest": 1, "Employer Interest": 1, "EPS Interest": 1}
    first = r.transactions[0]
    assert (first.date, first.amount_inr) == (date(2025, 4, 30), -24_000)
    assert max(t.date for t in r.transactions) == date(2026, 3, 31)


def test_ids_are_those_of_the_earlier_layout():
    """Otherwise the months already stored would be added again."""
    first = read(2025, (0, 0, 0), [ROW]).transactions[0]
    assert first.txn_id == _sha256_id("epf", MEMBER, "CONTRIB_EMP", "042025", 2_400_000)


def test_the_earlier_one_line_layout_still_reads():
    from tests.inbox_fakes import pdf
    r = EPFPDFImporter().parse(pdf(f"Member ID/Name {MEMBER} / ASHA",
                                   "Apr-2025 15-05-2025 CR Cont. For Due-Month 052025 2,00,000 15,000 24,000 22,750 1,250"))
    assert [(t.notes, t.date) for t in r.transactions][0] == ("Employee Share", date(2025, 5, 31))


def test_a_year_in_progress_has_no_interest_and_adds_up():
    r = read(2026, (100_000, 90_000, 5_000), [ROW] * 5)
    assert not r.warnings and not r.notes
    assert {t.txn_type for t in r.transactions} == {"CONTRIBUTION"}
    assert (r.epf_closing.epf_inr, r.epf_closing.pension_inr, r.epf_closing.day) == (423_750, 11_250, date(2026, 8, 31))


def test_a_shortfall_that_can_be_tds_is_recorded_as_tds_and_said():
    r = read(2025, (100_000, 90_000, 5_000), [ROW] * 12, (9_000, 8_000, 0), unlisted=300)
    tds = [t for t in r.transactions if t.notes == "TDS Deduction"]
    assert [(t.txn_type, t.amount_inr, t.date) for t in tds] == [("INTEREST", -300, date(2026, 3, 31))]
    assert not r.warnings and "300" in r.notes[0] and "26AS" in r.notes[0]


@pytest.mark.parametrize("kw", [
    dict(unlisted=5_000),                                       # more than TDS can be
    dict(unlisted=-300),                                        # more money than the lines explain
    dict(closing=[397_000, 370_700, 20_000]),                   # another column is off
    dict(total=(300_000, 273_000, 15_000)),                     # a row was not read
])
def test_anything_else_that_does_not_add_up_is_a_warning(kw):
    r = read(2025, (100_000, 90_000, 5_000), [ROW] * 12, (9_000, 8_000, 0), **kw)
    assert r.warnings and not [t for t in r.transactions if t.notes == "TDS Deduction"]


def test_no_closing_balance_is_a_warning():
    from tests.inbox_fakes import pdf
    r = EPFPDFImporter().parse(pdf(f"Member ID/Name {MEMBER} / ASHA"))
    assert "closing balance" in r.warnings[0]


def test_a_locked_passbook_says_so():
    result = EPFPDFImporter().parse(pdf("Member Passbook", password="secret"))
    assert result.transactions == [] and "password-protected" in result.errors[0]
