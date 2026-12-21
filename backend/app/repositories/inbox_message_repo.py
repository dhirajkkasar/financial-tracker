from sqlalchemy.orm import Session

from app.models.inbox_message import InboxMessage


class InboxMessageRepository:
    def __init__(self, db: Session):
        self.db = db

    def keys(self) -> set[str]:
        return set(self.db.scalars(self.db.query(InboxMessage.message_key).statement))
