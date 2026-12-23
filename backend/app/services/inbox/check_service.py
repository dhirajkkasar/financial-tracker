"""Check now: import what the mailbox holds, saving only what raises no doubt.

Every file is first imported into a throwaway copy of the database. Only if that shows no
problem is it imported for real. A dry run does the same with a copy in place of the real one.
"""
from __future__ import annotations

import logging
from datetime import date, datetime
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Callable, Optional

from app.middleware.error_handler import AppError, BackupFailed, ConflictError, NotFoundError, ValidationError
from app.repositories.local_backup import IBackup
from app.repositories.workspace import IWorkspace
from app.schemas.inbox import CheckedFile, CheckResponse
from app.schemas.responses.imports import ParsedTransactionPreview
from app.services.imports.trial import assess
from app.services.inbox.identify import IMPORTABLE
from app.services.inbox.inbox_service import InboxService, OpenedFile
from app.services.notifier import INotifier
from app.services.inbox.expected import MONTHLY, missing_statements, one_month_after

logger = logging.getLogger(__name__)

_running = threading.Lock()
_DONE = ("saved", "matched", "dismissed")


@dataclass
class _Trial:
    problems: list[str] = field(default_factory=list)       # cannot be imported at all
    doubts: list[str] = field(default_factory=list)         # could be, if the user agrees
    notes: list[str] = field(default_factory=list)          # worth telling, but no reason to wait
    balances_differ: bool = False
    added: int = 0
    matched: int = 0
    changes: int = 0
    new: list[ParsedTransactionPreview] = field(default_factory=list)

    @property
    def reasons(self) -> list[str]:
        return self.problems + self.doubts

    @property
    def shown(self) -> list[str]:
        return self.reasons + self.notes


@contextmanager
def _one_at_a_time():
    if not _running.acquire(blocking=False):
        raise ConflictError("A check is already running.")
    try:
        yield
    finally:
        _running.release()


class StatementCheckService:
    def __init__(self, inbox: InboxService, workspace: IWorkspace, backup: IBackup,
                 after_save: Optional[Callable[[], object]] = None, notifier: Optional[INotifier] = None):
        self._inbox = inbox
        self._workspace = workspace
        self._backup = backup
        self._after_save = after_save
        self._notifier = notifier

    # ── check ──────────────────────────────────────────────────────────────

    def check(self, dry_run: bool = False) -> CheckResponse:
        with _one_at_a_time():
            if dry_run:
                with self._workspace.copy() as copy:
                    return self._check(copy, dry_run=True)
            found = self._check(self._workspace, dry_run=False)
        if any(f.status == "saved" for f in found.files):
            self._saved()
        waiting = sum(f.status == "waiting" for f in found.files)
        missing = len(self.missing(datetime.now()))
        if (waiting or missing) and self._notifier is not None:
            said = [f"{waiting} file{'s are' if waiting > 1 else ' is'} waiting for you"] if waiting else []
            said += [f"{missing} monthly statement{'s have' if missing > 1 else ' has'} not come"] if missing else []
            self._notifier.notify("Portfolio tracker", " and ".join(said) + ". See the Imports page.")
        return found

    def _saved(self) -> None:
        """Values changed: today's snapshot, for the net worth chart."""
        if self._after_save is not None:
            try:
                self._after_save()
            except Exception as exc:
                logger.warning("After saving, the snapshot failed: %s", exc)

    def _check(self, target: IWorkspace, dry_run: bool) -> CheckResponse:
        with target.uow_factory() as uow:
            rows = uow.inbox_files.list()
            settled = {(r.message_key, r.digest) for r in rows if r.status != "waiting"}
            done = {r.digest for r in rows if r.status in _DONE}
        messages = self._inbox.open_waiting(settled, done)
        files = [f for m in messages for f in m.files]
        results = {id(f): self._result(f, f.status, [f.reason] if f.reason else []) for f in files if f.status != "ready"}

        save = _Saver(target, None if dry_run else self._backup)
        queue = [f for f in files if f.status == "ready"]
        while queue:
            held, progress = [], False
            for f in queue:
                trial = _try(target, f.kind, f.member_id, f)
                results[id(f)] = self._import(save, f, trial)
                if results[id(f)].status == "saved":
                    progress = True
                    self._record(target, f, results[id(f)])
                elif trial.balances_differ:
                    held.append(f)
            # A statement can be waiting for an earlier one that was further down.
            queue = held if progress else []

        for f in files:
            self._record(target, f, results[id(f)])
        with target.uow_factory() as uow:
            waiting = {r.message_key for r in uow.inbox_files.list("waiting")}
            for m in messages:
                if m.reason is None and m.header.key not in waiting:
                    uow.inbox_messages.add(m.header.key, "read")
        found = [results[id(f)] for f in files]
        if dry_run:
            found = [r.model_copy(update={"id": None, "batch_id": None}) for r in found]
        return CheckResponse(dry_run=dry_run, files=found, ignored=sum(m.reason is not None for m in messages))

    @staticmethod
    def _result(f: OpenedFile, status: str, reasons=(), **fields) -> CheckedFile:
        return CheckedFile(filename=f.filename, sender=f.header.sender, subject=f.header.subject, received_at=f.header.received_at,
                           kind=f.kind, member_id=f.member_id, status=status, reasons=list(reasons), **fields)

    def _import(self, save: "_Saver", f: OpenedFile, trial: _Trial) -> CheckedFile:
        if trial.reasons:
            return self._result(f, "waiting", trial.shown, added=trial.added, matched=trial.matched, new=trial.new)
        return self._save(save, f, trial)

    def _save(self, save: "_Saver", f: OpenedFile, trial: _Trial) -> CheckedFile:
        if trial.changes == 0:
            return self._result(f, "matched", trial.notes, matched=trial.matched)
        batch_id, errors = save(f)
        if errors:
            return self._result(f, "waiting", errors)
        return self._result(f, "saved", trial.notes, added=trial.added, matched=trial.matched, new=trial.new, batch_id=batch_id)

    @staticmethod
    def _record(target: IWorkspace, f: OpenedFile, result: CheckedFile) -> None:
        with target.uow_factory() as uow:
            row = uow.inbox_files.save(
                f.header.key, f.digest, filename=f.filename[:255], sender=f.header.sender[:255], subject=f.header.subject[:500],
                received_at=f.header.received_at, kind=f.kind, member_id=f.member_id, status=result.status,
                reasons=result.reasons, added=result.added, matched=result.matched, batch_id=result.batch_id)
            result.id = row.id

    # ── waiting files ──────────────────────────────────────────────────────

    def files(self, status: Optional[str] = None) -> list[CheckedFile]:
        with self._workspace.uow_factory() as uow:
            return [CheckedFile.model_validate(r) for r in uow.inbox_files.list(status)]

    def missing(self, now: datetime) -> list[dict]:
        """Monthly statements that have not come for a member who gets them."""
        with self._workspace.uow_factory() as uow:
            hidden = uow.statement_reminders.hidden_on(now.date())
            late = missing_statements(((f.member_id, f.kind, f.received_at) for f in uow.inbox_files.list()), now)
            return [m for m in late if (m["member_id"], m["kind"]) not in hidden]

    def remind_later(self, member_id: int, kind: str, now: datetime) -> date:
        """Leave a statement out of the missing ones for a month."""
        if kind not in MONTHLY:
            raise ValidationError(f"{kind} is not a monthly statement, so there is no reminder for it.")
        until = one_month_after(now.date())
        with self._workspace.uow_factory() as uow:
            if uow.members.get_by_id(member_id) is None:
                raise NotFoundError(f"There is no member with ID {member_id}.")
            uow.statement_reminders.hide(member_id, kind, until)
        return until

    def approve(self, file_id: int, member_id: Optional[int] = None) -> CheckedFile:
        """Save a waiting file in spite of its doubts, provided they are still the ones the user saw."""
        with _one_at_a_time():
            shown = self._waiting(file_id)
            if member_id is not None:
                with self._workspace.uow_factory() as uow:
                    if uow.members.get_by_id(member_id) is None:
                        raise ValidationError(f"There is no member with ID {member_id}.")
            member_id = member_id or shown.member_id
            if shown.kind not in IMPORTABLE:
                raise ConflictError("The tracker cannot read this kind of file yet, so there is nothing to save.")
            if member_id is None:
                raise ConflictError("Say which member this file belongs to.")
            f = self._inbox.reopen(shown, member_id)
            trial = _try(self._workspace, f.kind, member_id, f)
            if trial.problems or (trial.reasons and trial.shown != shown.reasons):
                self._record(self._workspace, f, self._result(f, "waiting", trial.shown))
                raise ConflictError("; ".join(trial.problems) if trial.problems else
                                    "What this file would do has changed since the last check: " + "; ".join(trial.reasons))
            result = self._save(_Saver(self._workspace, self._backup), f, trial)
            self._record(self._workspace, f, result)
            self._finish(f.header.key)
        if result.status == "saved":
            self._saved()
        return result

    def dismiss(self, file_id: int) -> CheckedFile:
        with _one_at_a_time():
            key = self._waiting(file_id).message_key
            with self._workspace.uow_factory() as uow:
                row = uow.inbox_files.get(file_id)
                row.status = "dismissed"
                uow.flush()
                result = CheckedFile.model_validate(row)
            self._finish(key)
            return result

    def _waiting(self, file_id: int):
        with self._workspace.uow_factory() as uow:
            row = uow.inbox_files.get(file_id)
            if row is None:
                raise NotFoundError(f"There is no inbox file {file_id}.")
            if row.status != "waiting":
                raise ConflictError(f"This file is not waiting: it is {row.status}.")
            return row

    def _finish(self, message_key: str) -> None:
        with self._workspace.uow_factory() as uow:
            if all(r.message_key != message_key for r in uow.inbox_files.list("waiting")):
                uow.inbox_messages.add(message_key, "read")


class _Saver:
    """Imports for real, after one backup before the first."""

    def __init__(self, target: IWorkspace, backup: Optional[IBackup]):
        self._target = target
        self._backup = backup

    def __call__(self, f: OpenedFile) -> tuple[Optional[int], list[str]]:
        if self._backup is not None:
            try:
                self._backup.take()
            except Exception as exc:
                logger.error("Backup before saving failed: %r", exc)
                raise BackupFailed("The backup before saving failed, so nothing was saved.") from exc
            self._backup = None
        done = _run(self._target, f.kind, f.member_id, f)[1]
        if done.errors:     # the trial had none, but part of it may have been written
            with self._target.uow_factory() as uow:
                uow.import_batches.undo(uow.import_batches.get(done.batch_id))
        return done.batch_id, done.errors


def _run(workspace: IWorkspace, kind: str, member_id: int, f: OpenedFile):
    fmt = f.filename.lower().rsplit(".", 1)[-1] if f.filename.lower().endswith((".pdf", ".txt")) else "csv"
    preview = workspace.orchestrator.preview(kind, fmt, f.content, member_id=member_id, filename=f.filename,
                                             subject=f.header.subject)
    result = workspace.orchestrator.pending(preview.preview_id)
    return result, workspace.orchestrator.commit(preview.preview_id), preview.transactions


def _try(workspace: IWorkspace, kind: str, member_id: int, f: OpenedFile) -> _Trial:
    with workspace.copy() as copy:
        try:
            result, done, new = _run(copy, kind, member_id, f)
        except (AppError, ValueError) as exc:
            return _Trial(problems=[getattr(exc, "message", None) or str(exc)])
        except Exception as exc:
            logger.warning("A %s file could not be imported: %s", kind, type(exc).__name__)
            return _Trial(problems=["the file could not be read"])
        found = assess(copy, result, done, member_id)
    return _Trial(problems=list(done.errors), doubts=found.doubts, notes=found.notes, balances_differ=found.balances_differ,
                  added=done.inserted, matched=done.skipped, changes=found.changes, new=new)
