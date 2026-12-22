from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.job_run import JobRun


class JobRunRepository:
    def __init__(self, db: Session):
        self.db = db

    def start(self, job: str, at: datetime) -> JobRun:
        row = JobRun(job=job, started_at=at)
        self.db.add(row)
        self.db.flush()
        return row

    def finish(self, row_id: int, ok: bool, detail: Optional[str], at: datetime) -> None:
        row = self.db.get(JobRun, row_id)
        row.ok, row.detail, row.finished_at = ok, (detail or "")[:2000] or None, at
        self.db.flush()

    def last(self, job: str, ok: Optional[bool] = None) -> Optional[JobRun]:
        q = self.db.query(JobRun).filter(JobRun.job == job, JobRun.finished_at.isnot(None))
        if ok is not None:
            q = q.filter(JobRun.ok == ok)
        return q.order_by(JobRun.finished_at.desc(), JobRun.id.desc()).first()
