from datetime import date
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


Amount = Annotated[float, Field(ge=0, allow_inf_nan=False)]


class MemberIncomeUpdate(BaseModel):
    """The year's income from outside the tracker per kind (an empty set clears it), or one total that includes everything."""

    member_id: int
    fy: str
    other_income: Optional[dict[Literal["SALARY", "RENT", "OTHER"], Amount]] = None
    total_income_inr: Optional[Amount] = None

    @model_validator(mode="after")
    def _one_of_them(self):
        if (self.other_income is None) == (self.total_income_inr is None):
            raise ValueError("Give either other_income or total_income_inr")
        return self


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
