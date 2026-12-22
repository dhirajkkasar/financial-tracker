from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_entry_rules, get_fd_detail_service
from app.schemas.fd_detail import FDDetailCreate, FDDetailUpdate, FDDetailResponse
from app.services.fd_detail_service import FDDetailService
from app.services.entry_rules import EntryRules

router = APIRouter(prefix="/assets/{asset_id}/fd-detail", tags=["fd-detail"])


@router.get("", response_model=FDDetailResponse)
def get_fd_detail(asset_id: int, svc: FDDetailService = Depends(get_fd_detail_service)):
    return svc.get(asset_id)


@router.post("", response_model=FDDetailResponse, status_code=status.HTTP_201_CREATED)
def create_fd_detail(
    asset_id: int,
    body: FDDetailCreate,
    svc: FDDetailService = Depends(get_fd_detail_service),
    confirm: bool = Query(False, description="The risk of typing this in was shown and accepted"),
    rules: EntryRules = Depends(get_entry_rules),
):
    rules.allow_change(asset_id, confirm, body.bank)
    return svc.create(asset_id, body)


@router.put("", response_model=FDDetailResponse)
def update_fd_detail(
    asset_id: int,
    body: FDDetailUpdate,
    svc: FDDetailService = Depends(get_fd_detail_service),
    confirm: bool = Query(False, description="The risk of typing this in was shown and accepted"),
    rules: EntryRules = Depends(get_entry_rules),
):
    rules.allow_change(asset_id, confirm)
    return svc.update(asset_id, body)
