from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session

from app.models.import_batch import ImportBatch, ImportChange
from app.repositories.row_changes import ChangeTracker, RowChange, conflicts, restore


class ImportBatchRepository:
    def __init__(self, db: Session):
        self.db = db

    def track(self) -> ChangeTracker:
        return ChangeTracker(self.db)

    def create(self, changes: list[RowChange], **fields) -> ImportBatch:
        batch = ImportBatch(changes=len(changes), **fields)
        batch.change_rows = [ImportChange(**vars(c)) for c in changes]
        self.db.add(batch)
        self.db.flush()
        return batch

    def get(self, batch_id: int) -> Optional[ImportBatch]:
        return self.db.query(ImportBatch).filter(ImportBatch.id == batch_id).first()

    def list(self, member_ids: Optional[list[int]] = None) -> list[ImportBatch]:
        q = self.db.query(ImportBatch)
        if member_ids is not None:
            q = q.filter(ImportBatch.member_id.in_(member_ids))
        return q.order_by(ImportBatch.id.desc()).all()

    def later_on_same_assets(self, batch: ImportBatch) -> list[int]:
        """Imports after this one, not undone, that changed any of the same holdings."""
        assets = {c.asset_id for c in batch.change_rows}
        rows = (
            self.db.query(ImportChange.batch_id, ImportChange.asset_id)
            .join(ImportBatch)
            .filter(ImportBatch.id > batch.id, ImportBatch.undone_at.is_(None))
            .distinct()
        )
        return sorted({batch_id for batch_id, asset_id in rows if asset_id in assets})

    def changed_since(self, batch: ImportBatch) -> bool:
        return conflicts(self.db, batch.change_rows)

    def undo(self, batch: ImportBatch) -> None:
        restore(self.db, batch.change_rows)
        batch.undone_at = datetime.utcnow()
        self.db.flush()
