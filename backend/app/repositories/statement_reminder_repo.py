from datetime import date

from sqlalchemy.orm import Session

from app.models.statement_reminder import StatementReminder


class StatementReminderRepository:
    def __init__(self, db: Session):
        self.db = db

    def hidden_on(self, day: date) -> set[tuple[int, str]]:
        """(member, kind) of the reminders still put off on that day"""
        rows = self.db.query(StatementReminder).filter(StatementReminder.hidden_until > day)
        return {(r.member_id, r.kind) for r in rows}

    def hide(self, member_id: int, kind: str, until: date) -> None:
        row = self.db.query(StatementReminder).filter_by(member_id=member_id, kind=kind).first()
        if row is None:
            row = StatementReminder(member_id=member_id, kind=kind)
            self.db.add(row)
        row.hidden_until = until
        self.db.flush()
