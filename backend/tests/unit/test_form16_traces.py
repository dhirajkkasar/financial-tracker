"""The government (TRACES) Form 16 layout: wrapped labels, values on their own line."""
from pathlib import Path

import pytest

from app.engine.form16_parser import parse_form16_text

TEXT = (Path(__file__).parent.parent / "fixtures" / "form16_traces_sample.txt").read_text()


def test_every_figure_is_read_from_its_own_row():
    f = parse_form16_text(TEXT)
    assert f.warnings == []
    assert (f.gross_salary, f.perquisites, f.profits_in_lieu) == (2_500_000, 480_000, 20_000)
    assert (f.exemptions_10, f.standard_deduction, f.professional_tax) == (25_000, 75_000, 2_500)
    assert f.total_taxable_income == 2_122_500
    assert f.tds == 400_000
    assert f.chapter_via == {
        "Section80C": 150_000, "Section80CCDEmployer": 100_000, "Section80D": 25_000}


def test_identity_period_and_regime():
    f = parse_form16_text(TEXT)
    assert (f.employer_tan, f.employee_pan) == ("BLRA00000Z", "ABCPE1234F")
    assert f.employer_name == "ACME TECHNOLOGIES PRIVATE LIMITED"
    assert (f.period_from, f.period_to) == ("2025-04-01", "2026-03-31")
    assert f.opted_out_115bac is False
    assert parse_form16_text(TEXT.replace("115BAC(1A)? No", "115BAC(1A)? Yes")).opted_out_115bac


@pytest.mark.parametrize("old, new, hint", [
    ("(b) 480000.00", "(b) 12.00", "17(1)"),                      # parts do not add to the total
    ("5. Total amount", "x", None),
    ("6. Income chargeable under the head \"Salaries\" [(3+1(e)-5] 2397500.00",
     "6. Income chargeable under the head \"Salaries\" [(3+1(e)-5] 1.00", "Salaries"),
    ("11. 275000.00", "11. 999.00", "Chapter VI-A"),
    ("other employer(s) 0.00", "other employer(s) 5.00", "other employer"),
    ("(b) 480000.00\n", "", "17(2)"),
])
def test_a_figure_that_does_not_tie_is_flagged(old, new, hint):
    assert old in TEXT
    warnings = parse_form16_text(TEXT.replace(old, new)).warnings
    if hint is None:
        assert warnings == []
    else:
        assert any(hint in w for w in warnings), warnings


def test_the_label_is_never_taken_for_the_employee_name():
    assert parse_form16_text(TEXT).employee_name == ""
