"""Table F of Schedule CG: gains by advance-tax period, tied to Schedule BFLA."""
from datetime import date

from app.engine.itr.portfolio_facts import split_gains
from tests.unit.test_itr2_builder_ay2026 import _build, _rich_draft

JUNE, SEPTEMBER, MARCH = date(2025, 6, 1), date(2025, 9, 1), date(2026, 3, 20)


def _only(split):
    return {cell: amount for cell, amount in split.items() if amount}


def test_each_gain_goes_to_the_period_of_its_sale():
    assert _only(split_gains([(JUNE, 100.4), (MARCH, 50.0)], 150, 2025)) == {"Upto15Of6": 100, "Up16Of3To31Of3": 50}


def test_losses_take_the_earliest_gains_first():
    """What is left must equal the income after set-off in Schedule BFLA."""
    dated = [(JUNE, 100.0), (SEPTEMBER, 80.0), (MARCH, 20.0)]
    assert _only(split_gains(dated, 90, 2025)) == {"Upto15Of9": 70, "Up16Of3To31Of3": 20}


def test_a_loss_in_one_period_is_taken_from_the_gains_of_the_others():
    assert _only(split_gains([(JUNE, 100.0), (SEPTEMBER, -30.0)], 70, 2025)) == {"Upto15Of6": 70}


def test_nothing_left_after_losses_means_nothing_to_split():
    assert _only(split_gains([(JUNE, 100.0)], 0, 2025)) == {}


def test_a_gain_without_a_date_counts_in_the_first_period():
    """So interest for late advance tax is never understated."""
    assert _only(split_gains([(MARCH, 50.0)], 80, 2025)) == {"Upto15Of6": 30, "Up16Of3To31Of3": 50}


def test_rounding_goes_to_the_largest_period():
    assert _only(split_gains([(JUNE, 10.4), (MARCH, 100.4)], 111, 2025)) == {"Upto15Of6": 10, "Up16Of3To31Of3": 101}


def test_the_form_shows_the_split():
    periods = {"stcg_111a": {"Upto15Of6": 100_000}, "ltcg": {"Up16Of3To31Of3": 50_000}}
    draft, _ = _rich_draft(gain_periods=periods)
    table = _build(draft=draft)["ITR"]["ITR2"]["ScheduleCGFor23"]["AccruOrRecOfCG"]
    assert table["ShortTermUnder20Per"]["DateRange"]["Upto15Of6"] == 100_000
    assert table["LongTermUnder12_5Per"]["DateRange"]["Up16Of3To31Of3"] == 50_000
    assert not any(table["ShortTermUnderAppRate"]["DateRange"].values())


def test_a_split_that_does_not_tie_to_the_income_is_reported():
    from app.engine.itr.schema_validation import ValidationReport, _check_totals

    draft, _ = _rich_draft(gain_periods={"stcg_111a": {"Upto15Of6": 1}, "ltcg": {"Upto15Of6": 50_000}})
    report = ValidationReport()
    _check_totals(_build(draft=draft)["ITR"]["ITR2"], report)
    assert "ShortTermUnder20Per" in str(report)
