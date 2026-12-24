from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query

import os
from datetime import datetime

from app.api.dependencies import get_inbox_service, get_scheduler, get_statement_check_service
from app.schemas.inbox import (
    CheckedFile, CheckResponse, MissingStatement, ReminderHidden, ReminderLater, ScheduleStatus,
    ConnectionTestResponse, IdentifiedMessage, InboxMessageHeader, InboxSettingsResponse, InboxSettingsUpdate,
)
from app.services.inbox.inbox_service import InboxService
from app.services.inbox.check_service import StatementCheckService
from app.services.scheduler import Scheduler

router = APIRouter(prefix="/inbox", tags=["inbox"])


@router.get("/settings", response_model=InboxSettingsResponse)
def get_inbox_settings(service: InboxService = Depends(get_inbox_service)):
    return service.settings()


@router.put("/settings", response_model=InboxSettingsResponse)
def update_inbox_settings(body: InboxSettingsUpdate, service: InboxService = Depends(get_inbox_service)):
    """Secrets go to the Keychain and are never returned."""
    return service.save_settings(body)


@router.post("/test", response_model=ConnectionTestResponse)
def test_inbox_connection(service: InboxService = Depends(get_inbox_service)):
    return service.test_connection()


@router.get("/messages", response_model=list[InboxMessageHeader])
def list_unprocessed_messages(service: InboxService = Depends(get_inbox_service)):
    """Messages not yet processed. Reading them changes nothing in the mailbox."""
    return service.unprocessed()


@router.post("/identify", response_model=list[IdentifiedMessage])
def identify_messages(service: InboxService = Depends(get_inbox_service)):
    """Open what is waiting and say what each file is and whose. Saves nothing."""
    return service.identify()


@router.post("/check", response_model=CheckResponse)
def check_now(
    dry_run: bool = Query(False, description="Report what would happen, and write nothing"),
    service: StatementCheckService = Depends(get_statement_check_service),
    scheduler: Scheduler = Depends(get_scheduler),
):
    """Import what is waiting. Only files that raise no doubt are saved; the others wait with a reason.
    A real check counts as this month's scheduled one, and sends the summary email."""
    return service.check(dry_run=True) if dry_run else scheduler.run("statements")


@router.get("/missing", response_model=list[MissingStatement])
def missing_statements(service: StatementCheckService = Depends(get_statement_check_service)):
    """Monthly statements (CDSL, MF Central, NPS, IBKR, Fidelity) not received for 35 days by a member who gets them."""
    return service.missing(datetime.now())


@router.post("/missing/later", response_model=ReminderHidden)
def remind_later(body: ReminderLater, service: StatementCheckService = Depends(get_statement_check_service)):
    """Do not mention this missing statement for a month, here or in the monthly email."""
    return {"hidden_until": service.remind_later(body.member_id, body.kind, datetime.now())}


@router.get("/status", response_model=ScheduleStatus)
def schedule_status(scheduler: Scheduler = Depends(get_scheduler)):
    """Last and next statement check, last price refresh, and the last error of each."""
    return {**scheduler.status(), "enabled": os.getenv("INBOX_SYNC_ENABLED", "0") == "1"}


@router.get("/files", response_model=list[CheckedFile])
def list_inbox_files(
    status: Optional[Literal["waiting", "saved", "matched", "dismissed", "duplicate"]] = None,
    service: StatementCheckService = Depends(get_statement_check_service),
):
    return service.files(status)


@router.post("/files/{file_id}/approve", response_model=CheckedFile)
def approve_inbox_file(
    file_id: int,
    member_id: Optional[int] = Query(None, description="Whose file it is, when the tracker could not tell"),
    service: StatementCheckService = Depends(get_statement_check_service),
):
    """Save a waiting file in spite of its reasons. 409 if those are no longer the ones shown."""
    return service.approve(file_id, member_id)


@router.post("/files/{file_id}/dismiss", response_model=CheckedFile)
def dismiss_inbox_file(file_id: int, service: StatementCheckService = Depends(get_statement_check_service)):
    return service.dismiss(file_id)
