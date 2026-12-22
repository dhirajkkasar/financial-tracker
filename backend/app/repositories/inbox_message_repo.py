from sqlalchemy.orm import Session

from app.models.inbox_message import InboxMessage


class InboxMessageRepository:
    def __init__(self, db: Session):
        self.db = db

    def keys(self) -> set[str]:
        return set(self.db.scalars(self.db.query(InboxMessage.message_key).statement))

    def add(self, key: str, status: str) -> None:
        if key not in self.keys():
            self.db.add(InboxMessage(message_key=key, status=status))
            self.db.flush()
