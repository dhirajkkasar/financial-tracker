"""What is due, from the last successful runs and the clock."""
from datetime import datetime

import pytest

from app.services.scheduler import due, next_check


def at(day, month=12, hour=9):
    return datetime(2026, month, day, hour)


@pytest.mark.parametrize("now, last_check, expected", [
    (at(19), at(21, 11), False),            # November's check is done; December's is not due yet
    (at(20), at(21, 11), True),             # from the 20th
    (at(20, hour=0), at(21, 11), True),
    (at(25), at(20, hour=7), False),        # done this month
    (at(5), at(21, 10), True),              # the Mac slept through November's 20th onwards: catch up
    (at(5), None, True),                    # never run
    (at(5, 1), at(20, 12), False),          # 5 January: December's ran
])
def test_statement_check_is_due_from_the_20th_until_it_succeeds(now, last_check, expected):
    assert ("statements" in due(now, {"statements": last_check, "prices": now})) == expected


@pytest.mark.parametrize("last_prices, expected", [(None, True), (at(21, hour=8), True), (at(21, hour=10), False), (at(22, hour=8), False)])
def test_prices_are_due_a_day_after_the_last_success(last_prices, expected):
    assert ("prices" in due(at(22), {"prices": last_prices, "statements": at(20)})) == expected


def test_next_check():
    assert next_check(at(5), at(21, 10)) == at(5)                       # overdue: now
    assert next_check(at(5), at(21, 11)) == at(20, hour=0)
    assert next_check(at(22), at(20)) == datetime(2027, 1, 20)
    assert next_check(at(19), at(21, 11)) == at(20, hour=0)


@pytest.mark.parametrize("last, last_try, expected", [
    ({}, None, False),                                                          # nothing to back up yet
    ({"statements": at(20)}, None, True),
    ({"statements": at(20), "backup": at(20)}, at(20), False),
    ({"statements": at(20), "backup": at(20), "saved": at(22, hour=8)}, at(20), True),     # a waiting file approved later
    ({"statements": at(20), "backup": at(1)}, at(21, hour=10), False),          # failed: tried again a day later
    ({"statements": at(20), "backup": at(1)}, at(21, hour=9), True),
    ({"statements": at(22, hour=8)}, at(22, hour=7), True),                     # new statements do not wait for that day
])
def test_backup_is_due_after_statements_were_saved(last, last_try, expected):
    assert ("backup" in due(at(22), {"prices": at(22), **last}, last_backup_try=last_try)) == expected
