from datetime import date
from typing import Optional, List
from pydantic import BaseModel


class AssetReturnsResponse(BaseModel):
    asset_id: int
    asset_name: str
    total_invested: float  # INR
    current_value: float  # INR
    absolute_return_pct: Optional[float] = None
    xirr_pct: Optional[float] = None
    cagr_pct: Optional[float] = None
    holding_days: Optional[int] = None
    xirr_message: Optional[str] = None


class ReturnResponse(BaseModel):
    asset_id: int
    asset_type: str
    xirr: Optional[float] = None
    cagr: Optional[float] = None
    absolute_return: Optional[float] = None
    alltime_pnl: Optional[float] = None  # unrealised + realised + dividends − fees
    total_invested: Optional[float] = None
    current_value: Optional[float] = None
    message: Optional[str] = None
    # FD/RD specific
    maturity_amount: Optional[float] = None
    accrued_value_today: Optional[float] = None
    days_to_maturity: Optional[int] = None
    # Currently held units and average cost (market-based assets only)
    total_units: Optional[float] = None
    avg_price: Optional[float] = None
    current_price: Optional[float] = None
    # Lot-based gain breakdown (None for non-lot assets)
    st_unrealised_gain: Optional[float] = None
    lt_unrealised_gain: Optional[float] = None
    st_realised_gain: Optional[float] = None
    lt_realised_gain: Optional[float] = None
    # FD/RD tax fields
    taxable_interest: Optional[float] = None
    potential_tax_30pct: Optional[float] = None
    # EPF: paid into the pension scheme (EPS), in none of the figures above
    pension_contributed: Optional[float] = None
    # Price cache metadata
    price_is_stale: Optional[bool] = None
    price_fetched_at: Optional[str] = None  # ISO datetime string


class LotResponse(BaseModel):
    lot_id: str
    buy_date: date
    buy_amount: float
    units: Optional[float] = None
    current_value: Optional[float] = None
    holding_days: Optional[int] = None
    is_short_term: Optional[bool] = None
    unrealised_gain: Optional[float] = None
    xirr_pct: Optional[float] = None


class LotsResponse(BaseModel):
    lots: List[LotResponse]


class OverviewReturnsResponse(BaseModel):
    total_invested: float  # INR
    total_current_value: float  # INR
    current_pnl: Optional[float] = None  # unrealised, open holdings
    alltime_pnl: Optional[float] = None  # unrealised + realised + dividends, closed holdings included
    absolute_return: Optional[float] = None
    xirr: Optional[float] = None
    st_unrealised_gain: Optional[float] = None
    lt_unrealised_gain: Optional[float] = None
    st_realised_gain: Optional[float] = None
    lt_realised_gain: Optional[float] = None
    total_taxable_interest: Optional[float] = None
    total_potential_tax: Optional[float] = None


class AssetTypeBreakdownEntry(BaseModel):
    asset_type: str
    total_invested: float
    total_current_value: float
    xirr: Optional[float] = None
    current_pnl: Optional[float] = None
    alltime_pnl: Optional[float] = None


class BreakdownResponse(BaseModel):
    breakdown: List[AssetTypeBreakdownEntry]


class OverviewResponse(BaseModel):
    total_invested: float  # INR
    current_value: float  # INR
    absolute_return_pct: Optional[float] = None
    xirr_pct: Optional[float] = None
    as_of: date


class AllocationEntry(BaseModel):
    asset_class: str
    value_inr: float
    pct_of_total: float


class ClassAgainstTarget(BaseModel):
    asset_class: str
    value_inr: float
    pct: float                               # of everything but real estate
    target_pct: Optional[int] = None         # None: no target set
    drift_pts: Optional[float] = None
    outside_range: bool = False
    move_inr: Optional[float] = None         # into (or, negative, out of) the class to reach the target
    new_money_inr: Optional[float] = None    # or added: to the class when below, to the others when above


class RealEstateShare(BaseModel):
    value_inr: float
    pct_of_total: float


class AllocationPlanResponse(BaseModel):
    targets_apply: bool                      # False when some members are left out
    band: int
    classes: List[ClassAgainstTarget]
    real_estate: Optional[RealEstateShare] = None


class AllocationResponse(BaseModel):
    total_value: float
    allocations: List[AllocationEntry]
    plan: AllocationPlanResponse


class AllocationTargetsUpdate(BaseModel):
    targets: dict[str, int]                  # a class left out has no target
    band: int = 5


class ClosedTotals(BaseModel):
    put_in: float
    cashed_out: float
    alltime_pnl: Optional[float] = None
    xirr: Optional[float] = None


class HoldingTotals(BaseModel):
    """XIRR and all-time P&L count closed holdings; invested, value and current P&L are what is held."""
    invested: float
    current_value: float
    current_pnl: float
    alltime_pnl: Optional[float] = None
    xirr: Optional[float] = None
    open_count: int
    closed_count: int
    closed: ClosedTotals


class HoldingGroup(HoldingTotals):
    key: str                                 # asset type (RD under FD, RSU under STOCK_US), asset class or member ID


class HoldingGroups(BaseModel):
    asset_type: List[HoldingGroup]
    asset_class: List[HoldingGroup]
    member: List[HoldingGroup]


class HoldingRow(BaseModel):
    asset_id: int
    name: str
    asset_type: str
    asset_class: str
    member_id: Optional[int] = None
    is_active: bool
    scheme_category: Optional[str] = None
    # None once closed
    invested: Optional[float] = None
    current_value: Optional[float] = None
    current_pnl: Optional[float] = None
    # over the whole life; None when the history cannot support a figure (see message)
    put_in: Optional[float] = None
    cashed_out: Optional[float] = None
    alltime_pnl: Optional[float] = None
    xirr: Optional[float] = None
    message: Optional[str] = None
    price_is_stale: Optional[bool] = None
    closed_on: Optional[date] = None
    opened_on: Optional[date] = None         # deposits
    matures_on: Optional[date] = None
    maturity_amount: Optional[float] = None
    days_to_maturity: Optional[int] = None
    valued_on: Optional[date] = None         # property and PPF: the day of the last value


class HoldingsResponse(BaseModel):
    holdings: List[HoldingRow]
    groups: HoldingGroups
    total: HoldingTotals


class GainerEntry(BaseModel):
    asset_id: int
    name: str
    asset_type: str
    total_invested: Optional[float] = None
    current_value: Optional[float] = None
    absolute_return_pct: Optional[float] = None
    xirr: Optional[float] = None


class GainersResponse(BaseModel):
    gainers: List[GainerEntry]
    losers: List[GainerEntry]


class BulkReturnResponse(BaseModel):
    returns: List[ReturnResponse]
