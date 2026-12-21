from typing import Optional

from sqlalchemy.orm import Session

from app.models.inbox_file import InboxFile


class InboxFileRepository:
    def __init__(self, db: Session):
        self.db = db

    def get(self, file_id: int) -> Optional[InboxFile]:
        return self.db.query(InboxFile).filter(InboxFile.id == file_id).first()

    def list(self, status: Optional[str] = None) -> list[InboxFile]:
        q = self.db.query(InboxFile)
        if status is not None:
            q = q.filter(InboxFile.status == status)
        return q.order_by(InboxFile.id).all()

    def save(self, message_key: str, digest: str, **fields) -> InboxFile:
        """One row per file of an email: a later check updates it."""
        row = self.db.query(InboxFile).filter_by(message_key=message_key, digest=digest).first()
        if row is None:
            row = InboxFile(message_key=message_key, digest=digest, **fields)
            self.db.add(row)
        else:
            for name, value in fields.items():
                setattr(row, name, value)
        self.db.flush()
        return row
