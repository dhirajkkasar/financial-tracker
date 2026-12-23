from datetime import date

import pytest

from app.engine.goal_projection import project

TODAY = date(2026, 1, 15)


def _p(**kw):
    return project(**{"current": 100000.0, "monthly": 0.0, "return_pct": 0.0, "target": 200000.0,
                      "target_date": date(2027, 1, 15), "today": TODAY, **kw})


def test_growth_is_a_yearly_rate():
    assert _p(return_pct=10.0).projected == pytest.approx(110000, abs=1)


def test_monthly_amounts_are_added_until_the_target_date():
    assert _p(monthly=5000.0).projected == pytest.approx(160000)


def test_behind_says_how_much_more_a_month_closes_the_gap():
    p = _p(monthly=5000.0)
    assert p.status == "BEHIND"
    assert p.extra_monthly == pytest.approx(40000 / 12, abs=0.01)
    assert _p(monthly=5000.0 + p.extra_monthly).status == "ON_TRACK"


def test_extra_monthly_takes_growth_into_account():
    p = _p(return_pct=12.0)
    assert _p(return_pct=12.0, monthly=p.extra_monthly).projected == pytest.approx(200000, abs=1)


def test_reached_whatever_the_projection():
    p = _p(current=250000.0, return_pct=0.0)
    assert (p.status, p.extra_monthly) == ("REACHED", None)


def test_a_date_that_has_passed_has_nothing_left_to_grow():
    p = _p(target_date=date(2025, 1, 1), monthly=5000.0, return_pct=10.0)
    assert (p.projected, p.status, p.extra_monthly) == (100000.0, "BEHIND", None)
