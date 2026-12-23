import logging
from typing import Optional

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_tax_service
from app.middleware.error_handler import ValidationError
from app.services.tax_service import TaxService
from app.engine.tax_engine import parse_fy
from app.schemas.tax import MemberIncomeUpdate, TaxPaymentCreate, TaxPaymentResponse

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/tax", tags=["tax"])


@router.get("/fiscal-years")
def get_fiscal_years(svc: TaxService = Depends(get_tax_service)):
    return {"fiscal_years": svc.get_available_fys()}


@router.get("/summary")
def get_tax_summary(
    fy: str = Query(..., description="Fiscal year label, e.g. '2024-25'"),
    member_id: Optional[int] = Query(None, description="Member ID — tax is per-PAN"),
    svc: TaxService = Depends(get_tax_service),
):
    try:
        parse_fy(fy)
    except ValueError as e:
        raise ValidationError(str(e))
    return svc.get_tax_summary(fy, member_id=member_id)


@router.put("/income")
def set_income(body: MemberIncomeUpdate, svc: TaxService = Depends(get_tax_service)):
    try:
        parse_fy(body.fy)
    except ValueError as e:
        raise ValidationError(str(e))
    return svc.set_total_income(body.member_id, body.fy, body.total_income_inr)


@router.post("/payments", response_model=TaxPaymentResponse, status_code=status.HTTP_201_CREATED)
def add_payment(body: TaxPaymentCreate, svc: TaxService = Depends(get_tax_service)):
    """Tax deducted by others or paid by the member. GET /tax/summary lists them in ``estimate``."""
    try:
        parse_fy(body.fy)
    except ValueError as e:
        raise ValidationError(str(e))
    return svc.add_payment(body)


@router.delete("/payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_payment(payment_id: int, svc: TaxService = Depends(get_tax_service)):
    svc.delete_payment(payment_id)


@router.get("/unrealised")
def get_unrealised(
    member_id: Optional[int] = Query(None, description="Member ID — tax is per-PAN"),
    svc: TaxService = Depends(get_tax_service),
):
    return svc.get_unrealised_summary(member_id=member_id)


@router.get("/harvest-opportunities")
def get_harvest_opportunities(
    member_id: Optional[int] = Query(None, description="Member ID — tax is per-PAN"),
    svc: TaxService = Depends(get_tax_service),
):
    return svc.get_harvest_opportunities(member_id=member_id)
