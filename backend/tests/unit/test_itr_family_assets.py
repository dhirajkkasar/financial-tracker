"""Schedule AL from the Family page: what things cost, and what was owed on 31 March."""
from datetime import date

import pytest

from app.engine.itr.family_assets import FamilyCard, amount, family_assets, owed_on

END = date(2026, 3, 31)


def _found(*cards, tracked=()):
    return family_assets(cards, END, tracked_property=list(tracked))


def _card(category, label="Test", **fields):
    return FamilyCard(category, label, {k.replace("_", " "): v for k, v in fields.items()})


@pytest.mark.parametrize("text, value", [
    ("₹25,00,000", 2_500_000), ("1 cr", 10_000_000), ("1.5 crore", 15_000_000), ("Rs 7 lakh", 700_000),
    ("11L", 1_100_000), (5000, 5000), ("", None), ("None", None), (None, None),
])
def test_amounts_are_read_as_people_write_them(text, value):
    assert amount(text) == value


def test_a_home_counts_at_the_owners_share_of_its_cost():
    found = _found(_card("PROPERTY", "Lake View", Cost="1 cr", Share="40%", Owners="A / B", Date_Acquired="09/11/2020",
                         Address="A-1, Lake Road, Baner, Pune 411045"))
    [home] = found.immovable
    assert home == {"description": "Lake View", "amount": 4_000_000, "line1": "A-1", "area": "Lake Road, Baner",
                    "city": "Pune", "pin": 411045}
    assert "40%" in found.sources["immovable"][0]


def test_a_home_with_two_owners_needs_a_share():
    found = _found(_card("PROPERTY", "Lake View", Cost="1 cr", Owners="A / B"))
    assert found.immovable == [] and "more than one owner" in found.notes[0]


def test_a_home_without_a_cost_is_asked_for_and_one_bought_later_is_not():
    assert "Lake View" in _found(_card("PROPERTY", "Lake View")).notes[0]
    later = _found(_card("PROPERTY", "Lake View", Cost="1 cr", Date_Acquired="01/04/2026"))
    assert (later.immovable, later.notes) == ([], [])


def test_a_home_in_the_tracker_too_is_listed_once():
    tracked = [{"description": "Lake View Flat 1", "amount": 9_000_000}, {"description": "Plot", "amount": 5}]
    found = _found(_card("PROPERTY", "Lake View", Cost="1 cr"), tracked=tracked)
    assert [(p["description"], p["amount"]) for p in found.immovable] == [("Lake View", 10_000_000), ("Plot", 5)]
    # Without a cost on the card, the tracker's is used with the card's address
    [first, _] = _found(_card("PROPERTY", "Lake View", Address="A-1, Baner, Pune 411045"), tracked=tracked).immovable
    assert (first["amount"], first["pin"]) == (9_000_000, 411045)


def test_a_loan_balance_is_worked_back_to_31_march():
    # One month at 1%: (100,000 + 11,000) / 1.01
    assert owed_on(100_000, date(2026, 4, 30), 12, 11_000, END) == pytest.approx(109_900.99, abs=0.01)
    assert owed_on(109_900.99, date(2026, 2, 28), 12, 11_000, END) == pytest.approx(100_000, abs=0.01)
    assert owed_on(10_000, date(2026, 1, 31), 12, 11_000, END) == 0            # paid off before then


def test_open_loans_are_owed_and_closed_ones_are_not():
    loan = dict(Amount="₹25,00,000", EMI="11,000", Interest_Rate="12%", Balance_Owed="1,00,000", Balance_As_Of="30/04/2026")
    found = _found(_card("LOAN", "Top-up", Status="Open", **loan), _card("LOAN", "Old", Status="Closed", **loan))
    assert found.amounts["liabilities"] == 109_901
    assert "Top-up" in found.sources["liabilities"][0] and "100,000 on 30/04/2026" in found.sources["liabilities"][0]


def test_a_loan_never_works_back_to_more_than_was_borrowed():
    found = _found(_card("LOAN", "Car", Amount="1,05,000", EMI="11,000", Interest_Rate="12", Balance_Owed="1,00,000",
                         Balance_As_Of="30/04/2026"))
    assert found.amounts["liabilities"] == 105_000


def test_an_open_loan_without_a_balance_is_asked_for():
    found = _found(_card("LOAN", "Top-up", Status="Open", Amount="25,00,000"))
    assert "liabilities" not in found.amounts and "Top-up" in found.notes[0]


def test_vehicles_add_up_unless_bought_later():
    found = _found(_card("VEHICLE", "Car", Cost="6 lakh"), _card("VEHICLE", "Scooter", Cost="1,00,000"),
                   _card("VEHICLE", "New", Cost="9 lakh", Bought_On="2026-05-01"))
    assert found.amounts["vehicles"] == 700_000


def test_life_insurance_counts_the_premiums_paid_not_the_cover():
    policy = _card("INSURANCE", "Term plan", Type="Life Insurance", Annual_Premium="14,000", Sum_Assured="1 cr",
                   Started_On="04/11/2023")
    assert _found(policy).amounts["insurance"] == 42_000                       # Nov 2023, 2024 and 2025
    assert _found(_card("INSURANCE", "Health", Type="Health Insurance", Annual_Premium="14,000")).amounts == {}
    unknown = _found(_card("INSURANCE", "Term plan", Type="Life Insurance", Annual_Premium="14,000"))
    assert "insurance" not in unknown.amounts
    assert "Started On" in unknown.notes[0] and "Annual Premium" not in unknown.notes[0]


def test_when_every_loan_is_closed_nothing_is_owed():
    assert _found(_card("LOAN", "Old", Status="Closed")).amounts == {"liabilities": 0}      # not last year's figure
