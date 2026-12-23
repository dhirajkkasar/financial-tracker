"""The household's target shares per asset class. One row: targets are for everyone's holdings together."""
from typing import Optional

from sqlalchemy import Integer
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class AllocationPlan(Base):
    __tablename__ = "allocation_plan"

    id: Mapped[int] = mapped_column(primary_key=True)
    equity_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)     # null: no target
    debt_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    gold_pct: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    band_pts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)     # how far off is worth mentioning
