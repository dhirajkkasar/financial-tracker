from datetime import date
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class MemberIncomeUpdate(BaseModel):
    member_id: int
    fy: str
    total_income_inr: float = Field(ge=0, allow_inf_nan=False)


PaymentKind = Literal["TDS", "TCS", "ADVANCE", "SELF_ASSESSMENT"]


class TaxPaymentCreate(BaseModel):
    member_id: int
    fy: str
    kind: PaymentKind
    description: Optional[str] = Field(None, max_length=255)
    paid_on: Optional[date] = None
    reference: Optional[str] = Field(None, max_length=100)      # challan number
    amount_inr: float = Field(ge=0.01, allow_inf_nan=False)


class TaxPaymentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: PaymentKind
    description: Optional[str] = None
    paid_on: Optional[date] = None
    reference: Optional[str] = None
    amount_inr: float
