from fastapi import APIRouter, Depends

from app.api.dependencies import get_inbox_service
from app.schemas.inbox import (
    ConnectionTestResponse, IdentifiedMessage, InboxMessageHeader, InboxSettingsResponse, InboxSettingsUpdate,
)
from app.services.inbox.inbox_service import InboxService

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
