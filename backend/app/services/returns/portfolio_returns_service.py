"""
PortfolioReturnsService — Orchestrates portfolio-level aggregations using strategy registry.
"""
import logging
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Callable, Optional

from sqlalchemy.orm import Session

from app.engine.allocation import check_targets, compare_with_targets, compute_allocation, find_top_gainers
from app.engine.lot_helper import LotHelper
from app.engine.net_worth_history import TrackedHolding
from app.engine.returns import compute_xirr, compute_absolute_return
from app.middleware.error_handler import NotFoundError, ValidationError
from app.repositories.unit_of_work import UnitOfWork, IUnitOfWorkFactory
from app.schemas.responses.returns import AssetReturnsResponse
from app.services.imports.nps_reconciler import scheme_key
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

# One heading on the Holdings page for types that are the same thing to the investor
_LISTED_UNDER = {"RD": "FD", "RSU": "STOCK_US"}


def _reported_type(asset_type: str) -> str:
    return _REPORTED_AS.get(asset_type, asset_type)


def _reported_class(asset) -> str:
    """What the holding is invested in. An NPS equity scheme (E) holds shares; every NPS scheme is stored as
    DEBT, which its tax strategy is keyed by."""
    if asset.asset_type.value == "NPS":
        key = scheme_key(asset.name, asset.identifier)
        if key and key[1] == "E":
            return "EQUITY"
    return asset.asset_class.value


_IST_AHEAD = timedelta(hours=5, minutes=30)      # created_at is UTC, every other date is local


@dataclass
class _Holding:
    asset: object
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


def _money_in_and_out(holding: _Holding) -> tuple[Optional[float], Optional[float]]:
    """(put in, cashed out) over the holding's life; None when the history cannot support a figure."""
    if not holding.cashflows:
        return None, None
    return (round(-sum(a for _, a in holding.cashflows if a < 0), 2),
            round(sum(a for _, a in holding.cashflows if a > 0), 2))


def _group_totals(holdings: list[_Holding]) -> dict:
    """The figures of a heading or total row, and those of its closed holdings alone."""
    t, closed = _totals(holdings), [h for h in holdings if not h.is_active]
    c, moved = _totals(closed), [_money_in_and_out(h) for h in closed]
    return {
        "invested": t.invested, "current_value": t.current_value, "current_pnl": t.current_pnl,
        "alltime_pnl": t.alltime_pnl, "xirr": t.xirr,
        "open_count": len(holdings) - len(closed), "closed_count": len(closed),
        "closed": {
            "put_in": round(sum(p or 0.0 for p, _ in moved), 2),
            "cashed_out": round(sum(o or 0.0 for _, o in moved), 2),
            "alltime_pnl": c.alltime_pnl, "xirr": c.xirr,
        },
    }


class PortfolioReturnsService:
    """Aggregates portfolio-level returns and metrics using strategy registry."""

    def __init__(
        self,
        db: Session,
        strategy_registry: IReturnsStrategyRegistry,
        read_factory: Optional[IUnitOfWorkFactory] = None,
    ):
        """``read_factory`` gives what figures are worked out from: a PortfolioReader, or else a UnitOfWork."""
        self.db = db
        self.strategy_registry = strategy_registry
        self._uow_factory: IUnitOfWorkFactory = lambda: UnitOfWork(db)
        self._read_factory: IUnitOfWorkFactory = read_factory or self._uow_factory

    def reading_from(self, reader: UnitOfWork) -> "PortfolioReturnsService":
        """The same service for several questions about one reading of the portfolio."""
        return PortfolioReturnsService(self.db, self.strategy_registry, lambda: reader)

    def get_asset_returns(self, asset_id: int) -> dict:
        """Compute returns for a single asset using its strategy."""
        with self._read_factory() as uow:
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
        with self._read_factory() as uow:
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
            holdings.append(_Holding(asset, _reported_type(asset_type), asset.is_active, response, cashflows))
        return holdings

    def get_holdings(self, asset_types: Optional[list[str]] = None, member_ids: Optional[list[int]] = None) -> dict:
        """Every holding, open and closed, and the totals by type, class and owner."""
        by: dict[str, Callable] = {
            "asset_type": lambda h: _LISTED_UNDER.get(h.asset_type, h.asset_type),
            "asset_class": lambda h: _reported_class(h.asset),
            "member": lambda h: str(h.asset.member_id),
        }
        with self._read_factory() as uow:
            holdings = self._compute_holdings(uow, member_ids, asset_types)
            groups = {}
            for name, key_of in by.items():
                grouped: dict[str, list[_Holding]] = {}
                for h in holdings:
                    grouped.setdefault(key_of(h), []).append(h)
                groups[name] = [{"key": key, **_group_totals(rows)} for key, rows in grouped.items()]
            return {
                "holdings": [self._holding_row(h, uow) for h in holdings],
                "groups": groups,
                "total": _group_totals(holdings),
            }

    def _holding_row(self, h: _Holding, uow) -> dict:
        r, asset = h.response, h.asset
        put_in, cashed_out = _money_in_and_out(h)
        row = {
            "asset_id": asset.id, "name": asset.name, "asset_type": h.asset_type,
            "asset_class": _reported_class(asset), "member_id": asset.member_id, "is_active": h.is_active,
            "scheme_category": asset.scheme_category,
            "invested": r.invested if h.is_active else None,
            "current_value": r.current_value if h.is_active else None,
            "current_pnl": r.current_pnl if h.is_active else None,
            "put_in": put_in, "cashed_out": cashed_out, "alltime_pnl": r.alltime_pnl, "xirr": r.xirr,
            "message": r.message, "price_is_stale": r.price_is_stale if h.is_active else None,
        }
        if not h.is_active:
            row["closed_on"] = self._closed_on(h, uow)
        if asset.asset_type.value in {"FD", "RD"} and (fd := uow.fd.get_by_asset_id(asset.id)):
            row.update(opened_on=fd.start_date, matures_on=fd.maturity_date, maturity_amount=r.maturity_amount)
            if h.is_active:
                row["days_to_maturity"] = r.days_to_maturity
        if asset.asset_type.value in {"REAL_ESTATE", "PPF"}:
            row["valued_on"] = max((v.date for v in uow.valuations.list_by_asset(asset.id)), default=None)
        return row

    @staticmethod
    def _closed_on(h: _Holding, uow) -> Optional[date]:
        if h.cashflows:
            return max(h.cashflows)[0]
        return max((t.date for t in uow.transactions.list_by_asset(h.asset.id)), default=None)

    def tracked_holdings(self, member_ids: Optional[list[int]] = None) -> list[TrackedHolding]:
        """Each holding's cashflows and the day it was entered, for the history of the money put in."""
        with self._read_factory() as uow:
            return [
                TrackedHolding((h.asset.created_at + _IST_AHEAD).date(), h.cashflows,
                               None if h.is_active else self._closed_on(h, uow))
                for h in self._compute_holdings(uow, member_ids)
            ]

    def get_breakdown(self, member_ids: Optional[list[int]] = None) -> dict:
        """One row per asset type: invested/current/current P&L from open holdings;
        XIRR and all-time P&L from open and closed holdings."""
        with self._read_factory() as uow:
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
        """Portfolio allocation by asset class with percentages, and the household's targets.

        Targets are for everyone's holdings together, so they are compared only when nobody is left out.
        """
        with self._read_factory() as uow:
            assets = uow.assets.list(active=True, member_ids=member_ids)
            entries = []

            for asset in assets:
                try:
                    asset_type = asset.asset_type.value
                    strategy = self.strategy_registry.get(asset_type)
                    response = strategy.compute(asset, uow)

                    current_value = response.current_value
                    if current_value and current_value > 0:
                        asset_class = _reported_class(asset)
                        entries.append({
                            "asset_class": asset_class,
                            "current_value": current_value,
                        })
                except Exception as e:
                    logger.warning("Error computing allocation for asset %d: %s", asset.id, str(e))

            targets, band = uow.allocation_plan.get()
            everyone = member_ids is None or {m.id for m in uow.members.list_all()} <= set(member_ids)

        allocation = compute_allocation(entries)
        values = {a["asset_class"]: a["value_inr"] for a in allocation["allocations"]}
        allocation["plan"] = {
            "targets_apply": everyone,
            "band": band,
            "classes": compare_with_targets(values, targets if everyone else {}, band),
        }
        return allocation

    def save_targets(self, targets: dict[str, int], band: int) -> None:
        problem = check_targets(targets, band)
        if problem:
            raise ValidationError(problem)
        with self._uow_factory() as uow:
            uow.allocation_plan.save(targets, band)

    def get_gainers(self, n: int = 5, member_ids: Optional[list[int]] = None) -> dict:
        """Return top N gainers and top N losers by absolute return %."""
        with self._read_factory() as uow:
            assets = uow.assets.list(active=True, member_ids=member_ids)
            entries = []

            for asset in assets:
                try:
                    asset_type = asset.asset_type.value
                    strategy = self.strategy_registry.get(asset_type)
                    response = strategy.compute(asset, uow)

                    invested = response.invested or 0.0
                    current = response.current_value
                    # without a price there is no return to rank, rather than a loss of everything
                    abs_pct = ((current - invested) / invested * 100) if invested > 0 and current is not None else None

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
        with self._read_factory() as uow:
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
