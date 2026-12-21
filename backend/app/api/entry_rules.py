from typing import Literal, Optional

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.dependencies import get_entry_rules
from app.models.asset import AssetType
from app.services.entry_rules import EntryRules

router = APIRouter(prefix="/entry-rules", tags=["entry-rules"])


class EntryRuleResponse(BaseModel):
    status: Literal["open", "confirm", "blocked"]
    message: str


@router.get("", response_model=EntryRuleResponse)
def get_entry_rule(asset_type: AssetType, identifier: Optional[str] = None, bank: Optional[str] = None,
                   rules: EntryRules = Depends(get_entry_rules)):
    """Whether this may be typed in, and the risk to show first."""
    rule = rules.typed(asset_type, identifier, bank)
    return EntryRuleResponse(status=rule.status, message=rule.message)
