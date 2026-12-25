"""Basic pay from the salary annexure some employers add to the Form 16. Made-up figures."""
import pytest

from app.engine.form16_parser import basic_pay


def _annexure(*rows, total="10,00,000.00"):
    return "\n".join(["Part B", "BASIC 1.00", "ANNEXURE TO FORM NO. 16", "Details of Salary Paid",
                      "1. Salary as per provisions contained in Sec 17(1)", *rows, "Total", total, "Place : X"])


REST = "ANN_HRA 4,00,000.00"


@pytest.mark.parametrize("rows, expected", [
    (("ANN_BASIC 6,00,000.00", REST), 600_000),
    (("Basic Salary 6,00,000.00", REST), 600_000),
    (("BASIC 5,00,000.00", "Dearness Allowance 60,000.00", "Arrears of Basic 40,000.00", REST), 600_000),
    (("ANN_SPL 6,00,000.00", REST), None),                       # no basic pay listed
    (("BASIC_NPS 6,00,000.00", REST), None),                     # not basic pay itself
    (("ANN_BASIC 5,00,000.00", REST), None),                     # the parts do not reach the total: misread
])
def test_basic_pay_is_read_only_when_the_parts_add_up(rows, expected):
    assert basic_pay(_annexure(*rows), 1_000_000) == expected


def test_the_annexure_must_match_the_salary_on_the_form():
    assert basic_pay(_annexure("ANN_BASIC 6,00,000.00", REST), 900_000) is None


def test_a_form_16_without_an_annexure_states_none():
    assert basic_pay("Form 16 Part B\nBASIC 6,00,000.00", 600_000) is None


def test_a_total_on_the_same_line_is_read_too():
    text = _annexure("ANN_BASIC 6,00,000.00", REST).replace("Total\n", "Total ")
    assert basic_pay(text, 1_000_000) == 600_000


def test_a_form_16_with_an_annexure_carries_it():
    from tests.unit.test_form16_traces import TEXT
    from app.engine.form16_parser import parse_form16_text

    rows = ("ANN_BASIC 12,00,000.00", "ANN_SPL 8,00,000.00")
    assert parse_form16_text(TEXT + "\n" + _annexure(*rows, total="20,00,000.00")).basic_salary == 1_200_000
    assert parse_form16_text(TEXT).basic_salary is None
