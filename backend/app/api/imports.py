import logging
from typing import Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from app.api.dependencies import get_entry_rules, get_file_import_service, get_import_batch_service
from app.middleware.error_handler import ValidationError
from app.schemas.responses.imports import ImportBatchResponse
from app.services.imports.batch_service import ImportBatchService
from app.services.entry_rules import EntryRules
from app.services.imports.file_import_service import FileImportService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/import", tags=["import"])


@router.post("/preview-file")
async def preview_file_import(
    source: str = Query(..., description="Importer source: zerodha/cas/nps/ppf/epf/fidelity_open/fidelity_closed/ibkr"),
    format: str = Query(..., description="File format: csv or pdf"),
    member_id: Optional[int] = Query(None, description="Member ID to associate imported assets with"),
    file: UploadFile = File(...),
    user_inputs: str | None = Form(None, description='JSON object; fidelity lots: {"ticker": "AMZN", "exchange_rates": {"2025-03": 86.5}}'),
    service: FileImportService = Depends(get_file_import_service),
    rules: EntryRules = Depends(get_entry_rules),
):
    """Read a file and try it on a copy of the database. `risks` have to be accepted when committing.

    For fidelity lots sources, user_inputs carries ticker + exchange rates.
    """
    rules.allow_upload(source)
    file_bytes = await file.read()

    importer_kwargs = {
        "filename": file.filename or "",
    }

    # Pass user_inputs as-is string if provided (will be validated by importer)
    if user_inputs:
        importer_kwargs["user_inputs"] = user_inputs

    try:
        response = service.preview(source, format, file_bytes, member_id, **importer_kwargs)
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
    accept_risks: bool = Query(False, description="Save although the preview listed risks"),
    service: FileImportService = Depends(get_file_import_service),
):
    """Commit a previously previewed file import."""
    response = service.commit(preview_id, accept_risks)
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
