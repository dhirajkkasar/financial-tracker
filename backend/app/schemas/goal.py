from datetime import date, datetime
from typing import Annotated, Literal, Optional, List
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

GoalName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
TargetAmount = Annotated[float, Field(gt=0, allow_inf_nan=False)]
MonthlyAmount = Annotated[float, Field(ge=0, allow_inf_nan=False)]
ReturnPct = Annotated[float, Field(ge=0, le=30, allow_inf_nan=False)]       # an assumption for the projection

TargetDate = Annotated[date, Field(le=date(2100, 12, 31))]       # a slip like 9999 would overflow the projection


class GoalCreate(BaseModel):
    name: GoalName
    target_amount_inr: TargetAmount  # INR
    target_date: TargetDate
    monthly_contribution_inr: MonthlyAmount = 0
    assumed_return_pct: ReturnPct = 12.0
    notes: Optional[str] = None


class GoalUpdate(BaseModel):
    name: Optional[GoalName] = None
    target_amount_inr: Optional[TargetAmount] = None
    target_date: Optional[TargetDate] = None
    monthly_contribution_inr: Optional[MonthlyAmount] = None
    assumed_return_pct: Optional[ReturnPct] = None
    notes: Optional[str] = None


class GoalAllocationCreate(BaseModel):
    asset_id: int
    allocation_pct: int


class GoalAllocationUpdate(BaseModel):
    allocation_pct: int


class GoalAllocationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    goal_id: int
    asset_id: int
    allocation_pct: int


class GoalAllocationWithAsset(BaseModel):
    id: int
    goal_id: int
    asset_id: int
    asset_name: str
    asset_type: str
    allocation_pct: int
    current_value_inr: Optional[float] = None
    value_toward_goal: Optional[float] = None


class HoldingShares(BaseModel):
    asset_id: int
    shares: dict[int, int]        # goal ID -> percent; together 100, or none at all


class ShareOutUpdate(BaseModel):
    holdings: List[HoldingShares]     # a holding left out keeps its shares


class GoalProjectionResponse(BaseModel):
    projected_inr: float
    status: Literal["REACHED", "ON_TRACK", "BEHIND"]
    extra_monthly_inr: Optional[float] = None       # what closes the gap when behind


class GoalResponse(BaseModel):
    id: int
    name: str
    target_amount_inr: float  # INR
    target_date: date
    notes: Optional[str] = None
    created_at: datetime
    current_value_inr: float = 0.0
    remaining_inr: float = 0.0
    progress_pct: float = 0.0
    monthly_contribution_inr: float = 0.0
    assumed_return_pct: float
    projection: GoalProjectionResponse
    allocations: List[GoalAllocationWithAsset] = []
