from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict

from app.schemas.itr_models import ReturnInput


class ItrPrepareRequest(BaseModel):
    member_id: int
    fy: str


class ItrFiscalYearsResponse(BaseModel):
    fiscal_years: list[str]


class ItrReturnSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    member_id: int
    fy_label: str
    ay_label: str
    revision: int = 0           # above 0: a copy that revises a filed return
    form_type: str
    status: str
    schema_version: Optional[str] = None
    generated_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime


class ItrReturnListResponse(BaseModel):
    returns: list[ItrReturnSummary]


class ItrReturnDetail(ItrReturnSummary):
    input: ReturnInput


class ItrFiledImportResponse(ItrReturnSummary):
    warnings: list[str] = []


class ItrSettleRequest(BaseModel):
    use: Literal["ours", "theirs", "typed"]
    amount: Optional[float] = None
    reason: str = ""


class ItrForm16UploadResponse(BaseModel):
    input: ReturnInput
    warnings: list[str]


class ItrDraftResponse(BaseModel):
    member_id: int
    fy_label: str
    ay_label: str
    form: str
    form_reasons: list[str]
    salary_taxable: float
    buckets: dict
    gross: dict
    tax: dict
    schedule_112a: dict
    setoff: dict
    carryforward: dict
    cyl: dict = {}
    foreign_assets: list = []
    foreign_income: list = []
    foreign_holdings: list = []
    regime_comparison: dict = {}
    dividend_periods: dict = {}
    gain_periods: dict = {}
    portfolio_assets: dict = {}
    needs_assets_liabilities: bool = False
    comparison: list = []
    warnings: list[str]
    blockers: list[str] = []


class ItrReadinessResponse(BaseModel):
    """What is still missing. Advice only: it never stops assembling or generating."""

    ready: bool
    missing: list[str]
    suggestions: list[str] = []
    sold: list[str]         # holdings with sales this year, to spot a statement not imported


class ItrValidationIssue(BaseModel):
    path: str
    message: str
    rule: str


class ItrValidationResponse(BaseModel):
    ok: bool
    form: str
    schema_version: str
    issues: list[ItrValidationIssue]
