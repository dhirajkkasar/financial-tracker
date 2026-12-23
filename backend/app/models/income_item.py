"""A rough yearly income the tracker cannot see: salary, rent or other. A stored 0 means there is none."""
from sqlalchemy import BigInteger, ForeignKey, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class IncomeItem(Base):
    __tablename__ = "income_items"
    __table_args__ = (UniqueConstraint("member_id", "fy_label", "kind", name="uq_income_item"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), nullable=False, index=True)
    fy_label: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)       # SALARY, RENT, OTHER
    amount_inr: Mapped[int] = mapped_column(BigInteger, nullable=False)  # paise, before any deduction
