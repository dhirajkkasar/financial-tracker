"""
PortfolioReturnsService — Orchestrates portfolio-level aggregations using strategy registry.
"""
import logging
from dataclasses import dataclass
from datetime import date
from typing import Optional

from sqlalchemy.orm import Session

from app.engine.allocation import compute_allocation, find_top_gainers
from app.engine.lot_helper import LotHelper
from app.engine.returns import compute_xirr, compute_absolute_return
from app.middleware.error_handler import NotFoundError
from app.repositories.unit_of_work import UnitOfWork, IUnitOfWorkFactory
from app.schemas.responses.returns import AssetReturnsResponse
from app.services.returns.strategies.registry import IReturnsStrategyRegistry

logger = logging.getLogger(__name__)

# Maps strategy-layer field names to legacy API field names
_STRATEGY_TO_API_FIELD_MAP = {
    "invested": "total_invested",
    "current_pnl": "absolute_return",
}

_API_FIELDS = [
    "asset_id", "asset_type", "invested", "current_value", "xirr", "cagr",
    "current_pnl", "alltime_pnl", "message",
    "maturity_amount", "accrued_value_today", "days_to_maturity",
    "total_units", "avg_price", "current_price",
    "st_unrealised_gain", "lt_unrealised_gain", "st_realised_gain", "lt_realised_gain",
    "taxable_interest", "potential_tax_30pct", "pension_contributed",
    "price_is_stale", "price_fetched_at",
]


def _transform_strategy_response_to_api(response: dict) -> dict:
    """Maps strategy-layer fields to legacy API field names for backward compatibility."""
    return {
        _STRATEGY_TO_API_FIELD_MAP.get(key, key): response.get(key)
        for key in _API_FIELDS
    }


# Types reported under another one. An SGB keeps its own type because its tax rules differ
# (12-month term, taxable interest, exempt redemption), but to the investor it is gold.
_REPORTED_AS = {"SGB": "GOLD"}


def _reported_type(asset_type: str) -> str:
    return _REPORTED_AS.get(asset_type, asset_type)


@dataclass
class _Holding:
    asset_type: str
    is_active: bool
    response: AssetReturnsResponse
    cashflows: list[tuple[date, float]]   # investor's view: money in < 0 < money out


@dataclass
class _Totals:
    invested: float
    current_value: float
    current_pnl: float
    alltime_pnl: Optional[float]
    xirr: Optional[float]


def _totals(holdings: list[_Holding]) -> _Totals:
    held = [h.response for h in holdings if h.is_active]
    current_value = sum(r.current_value or 0.0 for r in held)
    flows = [f for h in holdings for f in h.cashflows]
    if current_value > 0:
        flows = flows + [(date.today(), current_value)]
    alltime = [h.response.alltime_pnl for h in holdings if h.response.alltime_pnl is not None]
    return _Totals(
        invested=sum(r.invested or 0.0 for r in held),
        current_value=current_value,
        current_pnl=round(sum(r.current_pnl or 0.0 for r in held), 2),
        alltime_pnl=round(sum(alltime), 2) if alltime else None,
        xirr=compute_xirr(flows) if len(flows) >= 2 else None,
    )


class PortfolioReturnsService:
    """Aggregates portfolio-level returns and metrics using strategy registry."""

    def __init__(
        self,
        db: Session,
        strategy_registry: IReturnsStrategyRegistry,
    ):
        self.db = db
        self.strategy_registry = strategy_registry
        self._uow_factory: IUnitOfWorkFactory = lambda: UnitOfWork(db)

    def get_asset_returns(self, asset_id: int) -> dict:
        """Compute returns for a single asset using its strategy."""
        with self._uow_factory() as uow:
            asset = uow.assets.get_by_id(asset_id)
            if not asset:
                raise NotFoundError(f"Asset {asset_id} not found")

            asset_type = asset.asset_type.value
            strategy = self.strategy_registry.get(asset_type)
            response = strategy.compute(asset, uow)

            response_dict = response.model_dump(exclude_none=True)
            return _transform_strategy_response_to_api(response_dict)

    def get_asset_lots(self, asset_id: int) -> dict:
        """Compute FIFO lots and matched sells for a single asset using its strategy."""
        with self._uow_factory() as uow:
            asset = uow.assets.get_by_id(asset_id)
            if not asset:
                raise NotFoundError(f"Asset {asset_id} not found")

            asset_type = asset.asset_type.value
            strategy = self.strategy_registry.get(asset_type)
            lots = strategy.compute_lots(asset, uow)

            lot_dicts = []
            for lot in lots:
                lot_dict = lot.model_dump(exclude_none=True)
                if 'units' in lot_dict:
                    lot_dict['units_remaining'] = lot_dict.pop('units')
                lot_dicts.append(lot_dict)

            matched_sells = []
            if hasattr(strategy, 'stcg_days'):
                helper = LotHelper(stcg_days=strategy.stcg_days)
                matched_sells = helper.match(
                    *helper.build_lots_sells(uow.transactions.list_by_asset(asset_id))
                )

            return {
                "open_lots": lot_dicts,
                "matched_sells": matched_sells,
            }

    def _compute_holdings(self, uow, member_ids: Optional[list[int]], asset_types=None) -> list["_Holding"]:
        """Returns and investor cashflows per asset, closed ones included.

        The only source for portfolio totals: home, the per-type rows and the per-type
        pages all sum this list, so they cannot drift apart.
        """
        wanted = {_reported_type(t) for t in asset_types} if asset_types else None
        holdings = []
        for asset in uow.assets.list(active=None, member_ids=member_ids):
            asset_type = asset.asset_type.value
            if wanted and _reported_type(asset_type) not in wanted:
                continue
            try:
                strategy = self.strategy_registry.get(asset_type)
                response = strategy.compute(asset, uow)
                # An open holding without a value has no terminal inflow: its purchases
                # alone would read as a total loss.
                unvalued = asset.is_active and response.current_value is None
                cashflows = [] if unvalued else strategy.get_portfolio_cashflows(asset, uow)
            except Exception as e:
                logger.warning("Error computing returns for asset %d: %s", asset.id, str(e))
                continue
            holdings.append(_Holding(_reported_type(asset_type), asset.is_active, response, cashflows))
        return holdings

    def get_breakdown(self, member_ids: Optional[list[int]] = None) -> dict:
        """One row per asset type: invested/current/current P&L from open holdings;
        XIRR and all-time P&L from open and closed holdings."""
        with self._uow_factory() as uow:
            by_type: dict[str, list[_Holding]] = {}
            for h in self._compute_holdings(uow, member_ids):
                by_type.setdefault(h.asset_type, []).append(h)

        breakdown = []
        for asset_type, holdings in by_type.items():
            t = _totals(holdings)
            if t.invested <= 0 and t.current_value <= 0 and not t.alltime_pnl:
                continue
            breakdown.append({
                "asset_type": asset_type,
                "total_invested": t.invested,
                "total_current_value": t.current_value,
                "xirr": t.xirr,
                "current_pnl": t.current_pnl,
                "alltime_pnl": t.alltime_pnl or 0.0,
            })
        breakdown.sort(key=lambda x: x["total_current_value"] or 0, reverse=True)
        return {"breakdown": breakdown}

    def get_allocation(self, member_ids: Optional[list[int]] = None) -> dict:
        """Portfolio allocation by asset class with percentages.

        Only contains the 4 canonical classes: EQUITY, DEBT, GOLD, REAL_ESTATE.
        """
        with self._uow_factory() as uow:
            assets = uow.assets.list(active=True, member_ids=member_ids)
            entries = []

            for asset in assets:
                try:
                    asset_type = asset.asset_type.value
                    strategy = self.strategy_registry.get(asset_type)
                    response = strategy.compute(asset, uow)

                    current_value = response.current_value
                    if current_value and current_value > 0:
                        asset_class = asset.asset_class.value
                        entries.append({
                            "asset_class": asset_class,
                            "current_value": current_value,
                        })
                except Exception as e:
                    logger.warning("Error computing allocation for asset %d: %s", asset.id, str(e))

            return compute_allocation(entries)

    def get_gainers(self, n: int = 5, member_ids: Optional[list[int]] = None) -> dict:
        """Return top N gainers and top N losers by absolute return %."""
        with self._uow_factory() as uow:
            assets = uow.assets.list(active=True, member_ids=member_ids)
            entries = []

            for asset in assets:
                try:
                    asset_type = asset.asset_type.value
                    strategy = self.strategy_registry.get(asset_type)
                    response = strategy.compute(asset, uow)

                    invested = response.invested or 0.0
                    current = response.current_value or 0.0
                    abs_pct = ((current - invested) / invested * 100) if invested > 0 else None

                    entries.append({
                        "asset_id": asset.id,
                        "name": asset.name,
                        "asset_type": _reported_type(asset_type),
                        "total_invested": invested,
                        "current_value": current,
                        "absolute_return_pct": abs_pct,
                        "xirr": response.xirr,
                    })
                except Exception as e:
                    logger.warning("Error computing gainers for asset %d: %s", asset.id, str(e))

            gainers = find_top_gainers(entries, n=n, gainers=True)
            losers = find_top_gainers(entries, n=n, gainers=False)
            
            return {
                "gainers": gainers,
                "losers": losers,
            }

    def get_overview(self, asset_types: Optional[list[str]] = None, member_ids: Optional[list[int]] = None) -> dict:
        """Portfolio-level returns, optionally filtered by asset type."""
        with self._uow_factory() as uow:
            holdings = self._compute_holdings(uow, member_ids, asset_types)
        t = _totals(holdings)

        def total(field: str, rows) -> Optional[float]:
            values = [v for v in (getattr(h.response, field, None) for h in rows) if v is not None]
            return sum(values) if values else None

        held = [h for h in holdings if h.is_active]
        has_values = t.invested > 0 and t.current_value > 0
        return {
            "total_invested": t.invested,
            "total_current_value": t.current_value,
            "current_pnl": t.current_pnl,
            "alltime_pnl": t.alltime_pnl,
            "absolute_return": compute_absolute_return(t.invested, t.current_value) if has_values else None,
            "xirr": t.xirr,
            "st_unrealised_gain": total("st_unrealised_gain", held),
            "lt_unrealised_gain": total("lt_unrealised_gain", held),
            "st_realised_gain": total("st_realised_gain", holdings),
            "lt_realised_gain": total("lt_realised_gain", holdings),
            "total_taxable_interest": total("taxable_interest", held),
            "total_potential_tax": total("potential_tax_30pct", held),
        }
