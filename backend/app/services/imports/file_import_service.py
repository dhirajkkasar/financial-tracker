"""Files uploaded by hand: tried on a copy of the database first, like those from the mailbox.

What the trial doubts comes back as `risks`. A file with risks is saved only when they are accepted.
"""
from __future__ import annotations

import copy
import logging
from typing import Optional

from app.middleware.error_handler import BackupFailed, ConfirmationNeeded
from app.repositories.local_backup import IBackup
from app.repositories.workspace import IWorkspace
from app.schemas.responses.imports import ImportCommitResponse, ImportPreviewResponse
from app.services.imports.trial import assess

logger = logging.getLogger(__name__)


class FileImportService:
    def __init__(self, workspace: IWorkspace, backup: IBackup):
        self._workspace = workspace
        self._backup = backup

    def preview(self, source: str, fmt: str, content: bytes, member_id: Optional[int], **options) -> ImportPreviewResponse:
        orchestrator = self._workspace.orchestrator
        preview = orchestrator.preview(source, fmt, content, member_id=member_id, **options)
        result = orchestrator.pending(preview.preview_id)
        result.risks, notes = self._try(result, member_id)
        return preview.model_copy(update={"risks": result.risks, "notes": notes})

    def _try(self, result, member_id: Optional[int]) -> tuple[list[str], list[str]]:
        try:
            with self._workspace.copy() as trial:
                staged = copy.deepcopy(result)
                done = trial.orchestrator.commit(trial.orchestrator.stage(staged))
                found = assess(trial, staged, done, member_id)
            return done.errors + found.doubts, found.notes
        except Exception as exc:
            logger.warning("An uploaded file could not be tried first: %s", type(exc).__name__)
            return result.warnings + ["It could not be tried on a copy first, so what it would change is not known."], []

    def commit(self, preview_id: str, accept_risks: bool = False) -> Optional[ImportCommitResponse]:
        result = self._workspace.orchestrator.pending(preview_id)
        if result is None:
            return None
        if result.risks and not accept_risks:
            raise ConfirmationNeeded(" ".join(result.risks))
        try:
            self._backup.take()
        except Exception as exc:
            logger.error("Backup before saving failed: %r", exc)
            raise BackupFailed("The backup before saving failed, so nothing was saved.") from exc
        return self._workspace.orchestrator.commit(preview_id)
