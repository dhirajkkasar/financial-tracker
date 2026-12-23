"""A missing statement the user asked not to be reminded of until a day."""
from datetime import date

from sqlalchemy import Date, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class StatementReminder(Base):
    __tablename__ = "statement_reminders"
    __table_args__ = (UniqueConstraint("member_id", "kind", name="uq_statement_reminder"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), nullable=False)
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    hidden_until: Mapped[date] = mapped_column(Date, nullable=False)
