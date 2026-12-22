"""One file import, and every stored row it changed (so the import can be undone)."""
from datetime import date, datetime
from typing import Optional

from sqlalchemy import JSON, Date, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


class ImportBatch(Base):
    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    filename: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    member_id: Mapped[Optional[int]] = mapped_column(ForeignKey("members.id"), nullable=True, index=True)
    # First and last transaction dates in the file, duplicates included.
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_end: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    inserted: Mapped[int] = mapped_column(Integer, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, nullable=False)
    pruned: Mapped[int] = mapped_column(Integer, nullable=False)
    changes: Mapped[int] = mapped_column(Integer, nullable=False)      # rows in import_changes
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    undone_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    change_rows: Mapped[list["ImportChange"]] = relationship(
        back_populates="batch", cascade="all, delete-orphan", order_by="ImportChange.id")


class ImportChange(Base):
    """The net effect of an import on one row: `before` is null if the import created it,
    `after` is null if the import deleted it."""
    __tablename__ = "import_changes"

    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"), nullable=False, index=True)
    table_name: Mapped[str] = mapped_column(String(50), nullable=False)
    row_id: Mapped[int] = mapped_column(Integer, nullable=False)
    # Not a foreign key: undoing an import can remove the asset it points to.
    asset_id: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    before: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True), nullable=True)
    after: Mapped[Optional[dict]] = mapped_column(JSON(none_as_null=True), nullable=True)

    batch: Mapped[ImportBatch] = relationship(back_populates="change_rows")
