"""The hourly tick: jobs run when due, failures are tried again, and a second start does nothing."""
from datetime import datetime, timedelta

import pytest

from app.repositories.unit_of_work import UnitOfWork
from app.services.scheduler import Scheduler


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def ran():
    return []


def make(db, clock, ran, fail=(), notifier=None):
    def job(name):
        def run():
            ran.append((name, clock()))
            if name in fail:
                raise RuntimeError("no network")
            return f"{name} done"
        return run
    return Scheduler(lambda: UnitOfWork(db), {"prices": job("prices"), "statements": job("statements")}, clock, notifier)


def test_two_starts_on_one_day_run_each_job_once(db, ran):
    clock = Clock(datetime(2026, 12, 20, 9))
    make(db, clock, ran).tick()
    clock.now += timedelta(hours=3)
    make(db, clock, ran).tick()
    assert [name for name, _ in ran] == ["prices", "statements"]


def test_failed_run_is_tried_again_at_the_next_tick(db, ran):
    clock = Clock(datetime(2026, 12, 20, 9))
    make(db, clock, ran, fail={"statements"}).tick()
    clock.now += timedelta(hours=1)
    make(db, clock, ran).tick()
    assert [name for name, _ in ran] == ["prices", "statements", "statements"]
    status = make(db, clock, ran).status()
    assert status["statements"]["last_ok"] == clock.now and status["statements"]["last_error"] is None


def test_a_month_asleep_is_caught_up_with_one_check(db, ran):
    clock = Clock(datetime(2026, 11, 20, 9))
    make(db, clock, ran).tick()
    clock.now = datetime(2027, 1, 3, 9)            # nothing ran in December
    make(db, clock, ran).tick()
    make(db, clock, ran).tick()
    assert [name for name, _ in ran].count("statements") == 2


def test_error_is_kept_for_the_imports_page(db, ran):
    clock = Clock(datetime(2026, 12, 20, 9))
    make(db, clock, ran, fail={"prices"}).tick()
    assert make(db, clock, ran).status()["prices"]["last_error"] == "no network"


def test_a_job_can_be_run_on_demand_and_counts(db, ran):
    clock = Clock(datetime(2026, 12, 21, 9))
    s = make(db, clock, ran)
    assert s.run("statements") == "statements done"
    s.tick()
    assert [name for name, _ in ran] == ["statements", "prices"]


# ── through the API ────────────────────────────────────────────────────────

from app.api.dependencies import get_notifier            # noqa: E402
from app.main import app as _app                         # noqa: E402
from tests.fd_advices import hdfc                        # noqa: E402
from tests.inbox_fakes import mail                       # noqa: E402
from tests.integration.test_inbox_check import FakeBackup, api, backup, box, check, members  # noqa: E402,F401


class FakeNotifier:
    def __init__(self):
        self.sent = []

    def notify(self, title, message):
        self.sent.append((title, message))


@pytest.fixture
def notes():
    n = FakeNotifier()
    _app.dependency_overrides[get_notifier] = lambda: n
    yield n
    _app.dependency_overrides.pop(get_notifier, None)


def snapshot_dates(db):
    from app.models.snapshot import PortfolioSnapshot
    db.expire_all()
    return {s.date for s in db.query(PortfolioSnapshot)}


def test_check_now_counts_as_this_months_check_and_saving_takes_a_snapshot(api, box, db, notes):
    box.deliver(mail("asha@home.example", ("fd.pdf", hdfc())))
    assert check(api)["files"][0]["status"] == "saved"
    status = api.get("/inbox/status").json()
    assert status["statements"]["last_ok"] is not None and status["statements"]["last_error"] is None
    assert len(snapshot_dates(db)) == 1
    assert notes.sent == []


def test_a_dry_run_is_not_a_check(api, box, db, notes):
    check(api, dry_run=True)
    assert api.get("/inbox/status").json()["statements"]["last_ok"] is None and snapshot_dates(db) == set()


def test_waiting_file_is_a_notification(api, box, notes):
    box.deliver(mail("asha@home.example", ("fd.pdf", hdfc(maturity="2,99,746.00"))))
    check(api)
    assert len(notes.sent) == 1 and "1 file is waiting for you" in notes.sent[0][1]


def test_missing_statements_are_listed_from_what_arrived(api, box):
    box.deliver(mail("asha@home.example", ("fd.pdf", hdfc())))
    check(api)
    assert api.get("/inbox/missing").json() == []          # FD advices are not monthly


def test_a_failed_scheduled_run_is_a_notification(db, ran):
    n = FakeNotifier()
    clock = Clock(datetime(2026, 12, 20, 9))
    make(db, clock, ran, fail={"statements"}, notifier=n).tick()
    assert n.sent == [("Portfolio tracker", "The statement check failed: no network")]
