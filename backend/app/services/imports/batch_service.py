"""ImportBatchService — lists past imports and undoes them."""
from __future__ import annotations

from typing import Optional

from app.middleware.error_handler import ConflictError, NotFoundError
from app.models.import_batch import ImportBatch
from app.repositories.unit_of_work import IUnitOfWorkFactory


class ImportBatchService:
    def __init__(self, uow_factory: IUnitOfWorkFactory):
        self._uow_factory = uow_factory

    def list(self, member_ids: Optional[list[int]] = None) -> list[ImportBatch]:
        with self._uow_factory() as uow:
            return uow.import_batches.list(member_ids)

    def undo(self, batch_id: int) -> ImportBatch:
        """Put back every row the import changed, or refuse and change nothing."""
        with self._uow_factory() as uow:
            batch = uow.import_batches.get(batch_id)
            if batch is None:
                raise NotFoundError(f"Import #{batch_id} not found")
            if batch.undone_at is not None:
                raise ConflictError(f"Import #{batch_id} has already been undone.")
            if not batch.changes:
                raise ConflictError(f"Import #{batch_id} added nothing, so there is nothing to undo.")
            later = uow.import_batches.later_on_same_assets(batch)
            if later:
                names = ", ".join(f"#{i}" for i in reversed(later))
                raise ConflictError(f"Later imports changed the same holdings. Undo these first: {names}.")
            if uow.import_batches.changed_since(batch):
                raise ConflictError(
                    f"The holdings from import #{batch_id} were changed afterwards, so undoing it "
                    "would lose those changes."
                )
            uow.import_batches.undo(batch)
            return batch
