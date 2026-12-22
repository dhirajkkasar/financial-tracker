from typing import Optional
from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_entry_rules, get_asset_service
from app.models.asset import AssetType, AssetClass
from app.schemas.asset import AssetCreate, AssetUpdate, AssetResponse
from app.services.asset_service import AssetService
from app.services.entry_rules import EntryRules

router = APIRouter(prefix="/assets", tags=["assets"])


@router.post("", response_model=AssetResponse, status_code=status.HTTP_201_CREATED)
def create_asset(
    body: AssetCreate,
    service: AssetService = Depends(get_asset_service),
    confirm: bool = Query(False, description="The risk of typing this in was shown and accepted"),
    rules: EntryRules = Depends(get_entry_rules),
):
    rules.allow_new(body.asset_type, confirm, body.identifier)
    return service.create(body)


@router.get("", response_model=list[AssetResponse])
def list_assets(
    type: Optional[AssetType] = Query(None),
    asset_class: Optional[AssetClass] = Query(None),
    active: Optional[bool] = Query(None),
    member_ids: Optional[str] = Query(None, description="Comma-separated member IDs"),
    service: AssetService = Depends(get_asset_service),
):
    parsed_member_ids = [int(x.strip()) for x in member_ids.split(",") if x.strip()] if member_ids else None
    return service.list(asset_type=type, asset_class=asset_class, active=active, member_ids=parsed_member_ids)


@router.get("/{asset_id}", response_model=AssetResponse)
def get_asset(asset_id: int, service: AssetService = Depends(get_asset_service)):
    return service.get_by_id(asset_id)


@router.put("/{asset_id}", response_model=AssetResponse)
def update_asset(
    asset_id: int,
    body: AssetUpdate,
    service: AssetService = Depends(get_asset_service),
    confirm: bool = Query(False, description="The risk of typing this in was shown and accepted"),
    rules: EntryRules = Depends(get_entry_rules),
):
    rules.allow_change(asset_id, confirm)
    if body.asset_type is not None:
        rules.allow_new(body.asset_type, confirm, body.identifier)
    return service.update(asset_id, body)


@router.delete("/{asset_id}", response_model=AssetResponse)
def delete_asset(
    asset_id: int,
    service: AssetService = Depends(get_asset_service),
    confirm: bool = Query(False, description="The risk of typing this in was shown and accepted"),
    rules: EntryRules = Depends(get_entry_rules),
):
    rules.allow_change(asset_id, confirm)
    return service.delete(asset_id)
