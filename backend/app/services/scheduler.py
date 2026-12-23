"""What runs when. Decided from the last successful runs stored in the database, so a Mac that sleeps or is
off only delays work: the next tick catches up.

- prices (and a snapshot): when the last success is over a day old
- statements (the inbox check): from the 20th, when there was no success since the last 20th. Statements
  arrive between about the 3rd and the 20th; one check reads every email not read before.
- backup (Google Drive): when a statement check or an import came after the last one. After a failure, a day later
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from typing import Callable, Optional

from app.repositories.unit_of_work import IUnitOfWorkFactory
from app.services.notifier import INotifier

logger = logging.getLogger(__name__)

STATEMENT_DAY = 20
JOBS = ("prices", "statements", "backup")      # in this order: the backup holds what the check saved
_NAMES = {"prices": "The price refresh", "statements": "The statement check", "backup": "The Google Drive backup"}


def _period_start(now: datetime) -> datetime:
    """The 20th the statement check last became due."""
    this = now.replace(day=STATEMENT_DAY, hour=0, minute=0, second=0, microsecond=0)
    if now >= this:
        return this
    return (this.replace(day=1) - timedelta(days=1)).replace(day=STATEMENT_DAY)


def _backup_due(now: datetime, last_ok: dict[str, Optional[datetime]], last_try: Optional[datetime]) -> bool:
    changes = [at for at in (last_ok.get("statements"), last_ok.get("saved")) if at is not None]
    if not changes or (last_ok.get("backup") is not None and last_ok["backup"] >= max(changes)):
        return False
    return last_try is None or last_try < max(changes) or now - last_try >= timedelta(days=1)


def due(now: datetime, last_ok: dict[str, Optional[datetime]], last_backup_try: Optional[datetime] = None) -> list[str]:
    """`last_ok` holds the last success of each job, and under "saved" the last import."""
    found = []
    if last_ok.get("prices") is None or now - last_ok["prices"] >= timedelta(days=1):
        found.append("prices")
    if last_ok.get("statements") is None or last_ok["statements"] < _period_start(now):
        found.append("statements")
    if _backup_due(now, last_ok, last_backup_try):
        found.append("backup")
    return found


def next_check(now: datetime, last_ok: Optional[datetime]) -> datetime:
    if "statements" in due(now, {"statements": last_ok, "prices": now}):
        return now
    start = _period_start(now)
    return (start.replace(day=1) + timedelta(days=32)).replace(day=STATEMENT_DAY)


class Scheduler:
    def __init__(self, uow_factory: IUnitOfWorkFactory, jobs: dict[str, Callable[[], object]], clock: Callable[[], datetime],
                 notifier: Optional[INotifier] = None):
        self._uow_factory = uow_factory
        self._jobs = jobs
        self._clock = clock
        self._notifier = notifier

    def _due(self) -> list[str]:
        with self._uow_factory() as uow:
            last_ok = {job: getattr(uow.job_runs.last(job, ok=True), "finished_at", None) for job in JOBS}
            # A backup holds what was there when it started, not what was saved during the upload
            last_ok["backup"] = getattr(uow.job_runs.last("backup", ok=True), "started_at", None)
            last_try = getattr(uow.job_runs.last("backup"), "started_at", None)
            saved = uow.import_batches.last_saved_at()
        if saved is not None:       # import times are UTC, the schedule is local
            last_ok["saved"] = saved.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
        return [job for job in due(self._clock(), last_ok, last_try) if job in self._jobs]

    def tick(self) -> list[str]:
        """Run what is due. A failure is recorded and tried again at the next tick."""
        ran = []
        for job in JOBS:
            if job not in self._due():      # asked again each time: a check makes the backup due
                continue
            try:
                self.run(job)
            except Exception as exc:     # recorded; the next tick tries again
                if self._notifier is not None:
                    self._notifier.notify("Portfolio tracker", f"{_NAMES[job]} failed: {getattr(exc, 'message', None) or exc}")
            ran.append(job)
        return ran

    def run(self, job: str):
        with self._uow_factory() as uow:
            row_id = uow.job_runs.start(job, self._clock()).id
        try:
            result = self._jobs[job]()
        except Exception as exc:
            logger.warning("Scheduled %s failed: %s", job, exc)
            with self._uow_factory() as uow:
                uow.job_runs.finish(row_id, False, getattr(exc, "message", None) or str(exc), self._clock())
            raise
        with self._uow_factory() as uow:
            uow.job_runs.finish(row_id, True, None, self._clock())
        return result

    def status(self) -> dict:
        now = self._clock()
        found = {}
        with self._uow_factory() as uow:
            for job in JOBS:
                ok, last = uow.job_runs.last(job, ok=True), uow.job_runs.last(job)
                found[job] = {"last_ok": ok.finished_at if ok else None,
                              "last_error": last.detail if last is not None and not last.ok else None}
        found["statements"]["next"] = next_check(now, found["statements"]["last_ok"])
        return found
