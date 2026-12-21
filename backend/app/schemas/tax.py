from pydantic import BaseModel, Field


class MemberIncomeUpdate(BaseModel):
    member_id: int
    fy: str
    total_income_inr: float = Field(ge=0, allow_inf_nan=False)
