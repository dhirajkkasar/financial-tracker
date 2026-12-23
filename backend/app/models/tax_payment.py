"""Tax already paid towards a year: deducted by others, or paid by the member."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import BigInteger, Date, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TaxPayment(Base):
    __tablename__ = "tax_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    member_id: Mapped[int] = mapped_column(ForeignKey("members.id"), nullable=False, index=True)
    fy_label: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)       # TDS, TCS, ADVANCE, SELF_ASSESSMENT
    description: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    paid_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    reference: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)     # challan number
    amount_inr: Mapped[int] = mapped_column(BigInteger, nullable=False)  # paise
    created_at: Mapped[datetime] = mapped_column(default=datetime.utcnow, nullable=False)
