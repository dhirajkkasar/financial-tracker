"""Check now: import what the mailbox holds, saving only what raises no doubt.

Every file is first imported into a throwaway copy of the database. Only if that shows no
problem is it imported for real. A dry run does the same with a copy in place of the real one.
"""
from __future__ import annotations

import logging
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Optional

from app.importers.base import ImportResult
from app.middleware.error_handler import AppError, ConflictError, NotFoundError, ValidationError
from app.models.asset import AssetType
from app.repositories.local_backup import IBackup
from app.repositories.workspace import IWorkspace
from app.schemas.inbox import CheckedFile, CheckResponse
from app.schemas.responses.imports import ParsedTransactionPreview
from app.services.imports.nps_reconciler import scheme_key
from app.services.imports.cas_reconciler import MAX_DAYS_APART
from app.services.inbox.checks import Balance, Held, balance_problems, demat_differences, units_near, units_on
from app.services.inbox.identify import IMPORTABLE
from app.services.inbox.inbox_service import InboxService, OpenedFile

logger = logging.getLogger(__name__)

_running = threading.Lock()
_DONE = ("saved", "matched", "dismissed")


class BackupFailed(AppError):
    code = "BACKUP_FAILED"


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
    def __init__(self, inbox: InboxService, workspace: IWorkspace, backup: IBackup):
        self._inbox = inbox
        self._workspace = workspace
        self._backup = backup

    # ── check ──────────────────────────────────────────────────────────────

    def check(self, dry_run: bool = False) -> CheckResponse:
        with _one_at_a_time():
            if dry_run:
                with self._workspace.copy() as copy:
                    return self._check(copy, dry_run=True)
            return self._check(self._workspace, dry_run=False)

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
    fmt = "pdf" if f.filename.lower().endswith(".pdf") else "csv"
    preview = workspace.orchestrator.preview(kind, fmt, f.content, member_id=member_id, filename=f.filename)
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
        with copy.uow_factory() as uow:
            differ = balance_problems(_balances(result, uow, member_id))
            if differ and result.source == "cdsl":
                differ.append(_statement_needed(result, uow, member_id))
            notes = _demat_notes(result, uow, member_id)
            changes = uow.import_batches.get(done.batch_id).changes
    return _Trial(problems=list(done.errors), doubts=result.warnings + differ, notes=notes, balances_differ=bool(differ),
                  added=done.inserted, matched=done.skipped, changes=changes, new=new)


def _balances(result: ImportResult, uow, member_id: int) -> list[Balance]:
    """Printed closing units next to the tracker's, per holding. A holding can have several folios or plans."""
    if result.source in ("cas", "cdsl"):
        kind = AssetType.MF
        printed = [(s.isin, s.asset_name, max(s.date, result.period_end or s.date), s.closing_units) for s in result.snapshots]
        def key(asset): return asset.identifier
    elif result.source == "nps":
        kind = AssetType.NPS
        printed = [(scheme_key(c.name) or c.name, c.name, c.day, c.units) for c in result.closing_units]
        def key(asset): return scheme_key(asset.name, asset.identifier) or asset.name
    else:
        return []
    assets = {key(a): a for a in uow.assets.list(asset_type=kind, active=None, member_ids=[member_id])}
    grouped: dict = {}
    for k, name, day, units in printed:
        grouped.setdefault(k, []).append((name, day, units))
    found = []
    for k, parts in grouped.items():
        day = max(p[1] for p in parts)
        total = sum(p[2] for p in parts)
        rows = uow.transactions.list_by_asset(assets[k].id) if k in assets else []
        # A purchase near the end of a month can be in the next month's CDSL statement.
        held = units_near(rows, day, total, MAX_DAYS_APART, MAX_DAYS_APART) if result.source == "cdsl" else units_on(rows, day)
        found.append(Balance(parts[-1][0], day, total, held))
    return found


def _statement_needed(result: ImportResult, uow, member_id: int) -> str:
    """Which CAMS statement would fill the gap: from the last balance on record to the end of this one."""
    end = max(s.date for s in result.snapshots)
    isins = {s.isin for s in result.snapshots}
    known = [uow.cas_snapshots.get_latest_by_asset_id(a.id, before=result.statement_start)
             for a in uow.assets.list(asset_type=AssetType.MF, active=None, member_ids=[member_id]) if a.identifier in isins]
    dates = [s.date for s in known if s is not None]
    start = f"from {max(dates) + timedelta(days=1):%d %b %Y}" if dates else "from your first investment"
    return f"If a month is missing, request a CAMS statement {start} to {end:%d %b %Y}."


def _demat_notes(result: ImportResult, uow, member_id: int) -> list[str]:
    if not result.demat:
        return []
    assets = [a for kind in (AssetType.STOCK_IN, AssetType.GOLD, AssetType.SGB)
              for a in uow.assets.list(asset_type=kind, active=None, member_ids=[member_id])]
    return demat_differences(result.demat, [Held(a.name, a.identifier, uow.transactions.list_by_asset(a.id)) for a in assets])
