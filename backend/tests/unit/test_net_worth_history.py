"""Money put in over time, and from when the recorded net worth is complete."""
from datetime import date

from app.engine.net_worth_history import TrackedHolding, net_put_in, tracked_since


def _h(created, *flows, closed=None):
    return TrackedHolding(created, [(date.fromisoformat(d), a) for d, a in flows], closed and date.fromisoformat(closed))


D = date.fromisoformat


def test_money_put_in_is_payments_less_what_came_back_by_that_day():
    hs = [_h(D("2025-01-01"), ("2025-01-01", -100.0), ("2025-03-01", 30.0), ("2025-06-01", -50.0))]
    assert net_put_in(hs, D("2025-02-01")) == 100.0
    assert net_put_in(hs, D("2025-03-01")) == 70.0
    assert net_put_in(hs, D("2025-12-31")) == 120.0


def test_complete_from_the_day_the_last_old_holding_was_entered():
    hs = [_h(D("2025-03-10"), ("2020-01-01", -100.0)), _h(D("2025-03-20"), ("2021-01-01", -100.0)),
          _h(D("2025-09-01"), ("2025-09-01", -100.0))]     # bought when entered: not late
    assert tracked_since(hs) == D("2025-03-20")


def test_a_small_late_entry_does_not_restart_the_history():
    hs = [_h(D("2025-03-10"), ("2020-01-01", -10000.0)), _h(D("2025-08-01"), ("2021-01-01", -50.0))]
    assert tracked_since(hs) == D("2025-03-10")


def test_a_holding_closed_before_it_was_entered_never_changed_the_net_worth():
    hs = [_h(D("2025-03-10"), ("2020-01-01", -100.0)),
          _h(D("2025-10-01"), ("2020-01-01", -100.0), ("2022-01-01", 120.0), closed="2022-01-01")]
    assert tracked_since(hs) == D("2025-03-10")


def test_nothing_entered_late():
    assert tracked_since([_h(D("2025-03-10"), ("2025-03-05", -100.0))]) is None
    assert tracked_since([]) is None
