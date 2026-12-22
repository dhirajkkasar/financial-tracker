from datetime import date, datetime, timezone
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, field_serializer


class ParsedTransactionPreview(BaseModel):
    """One parsed transaction row shown in the import preview UI."""
    txn_id: str
    asset_name: str
    asset_type: str
    txn_type: str
    date: date
    units: Optional[float] = None
    amount_inr: float
    notes: Optional[str] = None
    is_duplicate: bool = False


class ImportPreviewResponse(BaseModel):
    """Response for POST /imports/preview"""
    preview_id: str
    new_count: int
    duplicate_count: int
    transactions: List[ParsedTransactionPreview]
    warnings: List[str] = []
    risks: List[str] = []       # to be accepted before it is saved
    notes: List[str] = []


class ImportCommitResponse(BaseModel):
    """Response for POST /imports/commit/{preview_id}"""
    inserted: int
    skipped: int
    errors: List[str] = []
    pruned: int = 0
    batch_id: Optional[int] = None


class ImportBatchResponse(BaseModel):
    """One past import. `changes` counts stored rows it touched; 0 means nothing to undo."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    source: str
    filename: Optional[str] = None
    member_id: Optional[int] = None
    period_start: Optional[date] = None
    period_end: Optional[date] = None
    inserted: int
    skipped: int
    pruned: int
    changes: int
    created_at: datetime
    undone_at: Optional[datetime] = None

    @field_serializer("created_at", "undone_at")
    def _utc(self, value: Optional[datetime]) -> Optional[str]:
        """Stored as UTC without a zone; say so, or a browser reads it as its own time."""
        return None if value is None else value.replace(tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")
