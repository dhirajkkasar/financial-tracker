import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from app.api.dependencies import get_import_batch_service, get_import_orchestrator
from app.middleware.error_handler import ValidationError
from app.schemas.responses.imports import ImportBatchResponse
from app.services.imports.batch_service import ImportBatchService
from app.services.imports.orchestrator import ImportOrchestrator

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/import", tags=["import"])


@router.post("/preview-file")
async def preview_file_import(
    source: str = Query(..., description="Importer source: zerodha/cas/nps/ppf/epf/fidelity_open/fidelity_closed/ibkr"),
    format: str = Query(..., description="File format: csv or pdf"),
    member_id: Optional[int] = Query(None, description="Member ID to associate imported assets with"),
    file: UploadFile = File(...),
    user_inputs: str | None = Form(None, description='JSON object; fidelity lots: {"ticker": "AMZN", "exchange_rates": {"2025-03": 86.5}}'),
    orchestrator: ImportOrchestrator = Depends(get_import_orchestrator),
):
    """Preview a file import using ImportOrchestrator.

    For fidelity lots sources, user_inputs carries ticker + exchange rates.
    """
    file_bytes = await file.read()

    importer_kwargs = {
        "filename": file.filename or "",
    }

    # Pass user_inputs as-is string if provided (will be validated by importer)
    if user_inputs:
        importer_kwargs["user_inputs"] = user_inputs

    try:
        response = orchestrator.preview(source, format, file_bytes, member_id=member_id, **importer_kwargs)
    except ValueError as exc:
        # Unknown importer returns 400, validation errors return 422
        error_msg = str(exc)
        if "No importer for" in error_msg:
            raise HTTPException(status_code=400, detail=error_msg)
        raise HTTPException(status_code=422, detail=error_msg)
    except ValidationError as exc:
        # Validation errors from pipeline already mapped to 422
        raise
    
    return response


@router.post("/commit-file/{preview_id}")
def commit_file_import(
    preview_id: str,
    orchestrator: ImportOrchestrator = Depends(get_import_orchestrator),
):
    """Commit a previously previewed file import."""
    response = orchestrator.commit(preview_id)
    if response is None:
        raise HTTPException(status_code=404, detail="Preview not found or expired")
    return response


@router.get("/batches", response_model=list[ImportBatchResponse])
def list_import_batches(
    member_ids: Optional[str] = Query(None, description="Comma-separated member IDs"),
    service: ImportBatchService = Depends(get_import_batch_service),
):
    """Past imports, newest first."""
    parsed = [int(x.strip()) for x in member_ids.split(",") if x.strip()] if member_ids else None
    return service.list(parsed)


@router.post("/batches/{batch_id}/undo", response_model=ImportBatchResponse)
def undo_import_batch(batch_id: int, service: ImportBatchService = Depends(get_import_batch_service)):
    """Restore everything the import changed. 409 if later changes depend on it."""
    return service.undo(batch_id)
