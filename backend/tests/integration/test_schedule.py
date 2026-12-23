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


def with_backup(db, clock, ran, fail=(), notifier=None):
    s = make(db, clock, ran, fail, notifier)

    def backup():
        ran.append(("backup", clock()))
        if "backup" in fail:
            raise RuntimeError("no network")
    s._jobs["backup"] = backup
    return s


def test_backup_follows_the_statement_check_in_the_same_tick_and_only_once(db, ran):
    clock = Clock(datetime(2026, 12, 20, 9))
    with_backup(db, clock, ran).tick()
    clock.now += timedelta(hours=1)
    with_backup(db, clock, ran).tick()
    assert [name for name, _ in ran] == ["prices", "statements", "backup"]


def test_no_backup_after_a_failed_check(db, ran):
    with_backup(db, Clock(datetime(2026, 12, 20, 9)), ran, fail={"statements"}).tick()
    assert [name for name, _ in ran] == ["prices", "statements"]


def test_check_now_is_backed_up_at_the_next_tick(db, ran):
    clock = Clock(datetime(2026, 12, 21, 9))
    with_backup(db, clock, ran).run("statements")
    clock.now += timedelta(minutes=30)
    with_backup(db, clock, ran).tick()
    assert [name for name, _ in ran] == ["statements", "prices", "backup"]


def test_a_file_saved_later_is_backed_up_too(db, ran):
    from datetime import timezone
    from app.models.import_batch import ImportBatch
    clock = Clock(datetime(2026, 12, 20, 9))
    with_backup(db, clock, ran).tick()
    clock.now += timedelta(hours=5)
    saved = (clock.now - timedelta(minutes=10)).astimezone(timezone.utc).replace(tzinfo=None)     # batches are in UTC
    db.add(ImportBatch(source="cas", created_at=saved, inserted=1, skipped=0, pruned=0, changes=1))
    db.commit()
    with_backup(db, clock, ran).tick()
    with_backup(db, clock, ran).tick()
    assert [name for name, _ in ran].count("backup") == 2


def test_a_failed_backup_is_told_and_kept_and_does_not_undo_the_check(db, ran):
    n = FakeNotifier()
    clock = Clock(datetime(2026, 12, 20, 9))
    s = with_backup(db, clock, ran, fail={"backup"}, notifier=n)
    s.tick()
    assert n.sent == [("Portfolio tracker", "The Google Drive backup failed: no network")]
    status = s.status()
    assert status["backup"] == {"last_ok": None, "last_error": "no network"}
    assert status["statements"]["last_ok"] == clock.now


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
    assert status["backup"] == {"last_ok": None, "last_error": None}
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
