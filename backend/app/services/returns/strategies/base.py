"""
AssetReturnsStrategy — template method pattern.

compute() orchestrates the calculation. Subclasses override only the hooks
that differ from the default. This keeps each leaf class to ~3 lines.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from typing import ClassVar, Optional

from app.engine.returns import (
    compute_xirr, compute_cagr, compute_absolute_return,
    OUTFLOW_TYPES, INFLOW_TYPES, EXCLUDED_TYPES,
)
from app.repositories.unit_of_work import UnitOfWork
from app.schemas.responses.returns import AssetReturnsResponse

# Registry for @register_strategy decorator
_STRATEGY_REGISTRY: dict[str, type["AssetReturnsStrategy"]] = {}


def register_strategy(asset_type: str):
    """Class decorator: register a strategy class for an asset type string."""
    def decorator(cls):
        _STRATEGY_REGISTRY[asset_type] = cls
        return cls
    return decorator


class AssetReturnsStrategy(ABC):
    """
    Template method: compute() orchestrates, hooks are overridden by subclasses.

    Default implementations:
        get_invested_value() → sum of outflow transaction amounts
        build_cashflows()    → standard inflow/outflow list for XIRR
        compute_lots()       → [] (not supported; override in MarketBasedStrategy)
    """

    def compute(self, asset, uow: UnitOfWork) -> AssetReturnsResponse:
        invested = self.get_invested_value(asset, uow)
        current = self.get_current_value(asset, uow)
        cashflows = self.build_cashflows(asset, uow)
        if current is not None and current > 0:
            cashflows = cashflows + [(date.today(), -current)]
        xirr = compute_xirr(cashflows, asset_name=asset.name) if len(cashflows) >= 2 else None
        pnl = (current - invested) if (current is not None and current > 0 and invested is not None and invested > 0) else None
        pnl_pct = (pnl / invested * 100) if (pnl is not None and invested is not None and invested > 0) else None
        return AssetReturnsResponse(
            asset_id=asset.id,
            asset_name=asset.name,
            asset_type=asset.asset_type.value,
            is_active=asset.is_active,
            invested=invested,
            current_value=current,
            current_pnl=pnl,
            current_pnl_pct=pnl_pct,
            alltime_pnl=pnl,
            xirr=xirr,
        )

    def get_invested_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        """Default: sum of outflow transaction amounts (in INR, converted from paise)."""
        txns = uow.transactions.list_by_asset(asset.id)
        outflows = [abs(t.amount_inr / 100) for t in txns if t.type.value in OUTFLOW_TYPES]
        return sum(outflows) if outflows else 0.0

    @abstractmethod
    def get_current_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        """Must be implemented by each strategy."""
        ...

    def build_cashflows(self, asset, uow: UnitOfWork) -> list[tuple[date, float]]:
        """
        Default: iterate all non-excluded transactions, negate DB sign.

        DB stores outflows as negative paise (BUY, SIP, CONTRIBUTION, VEST).
        Negating gives a positive cashflow for outflows — consistent with the
        convention used throughout the strategy layer. compute() appends the
        terminal inflow (current_value, negated) so compute_xirr sees mixed signs.
        """
        txns = uow.transactions.list_by_asset(asset.id)
        return [
            (t.date, -(t.amount_inr / 100))
            for t in txns
            if t.type.value not in EXCLUDED_TYPES
        ]

    def compute_lots(self, asset, uow: UnitOfWork) -> list:
        """Default: lots not supported. Override in MarketBasedStrategy."""
        return []

    def get_portfolio_cashflows(self, asset, uow: UnitOfWork) -> list[tuple[date, float]]:
        """
        Cashflows for portfolio-level XIRR aggregation (no terminal value included).

        Uses raw DB sign: outflows are negative (BUY, SIP, CONTRIBUTION, VEST),
        inflows are positive (SELL, INTEREST, DIVIDEND, etc.). The caller appends
        the portfolio terminal inflow (+total_current_value) once all assets are
        aggregated.

        Default: all non-excluded transactions — correct for market-based assets
        where partial sells/dividends are real cash events. ValuationBasedStrategy
        overrides this to outflow-only to avoid double-counting embedded interest.
        """
        txns = uow.transactions.list_by_asset(asset.id)
        return [
            (t.date, t.amount_inr / 100.0)
            for t in txns
            if t.type.value not in EXCLUDED_TYPES
        ]

    def get_alltime_pnl(self, asset, uow: UnitOfWork, current_value: Optional[float]) -> Optional[float]:
        """Money out + today's value − money in, over the asset's whole life.

        Covers unrealised and realised profit, dividends and fees with one sum, from the
        same cashflows XIRR uses, so the two can never disagree. None when the history
        cannot support a figure (no cashflows, or an open holding without a price).
        """
        flows = self.get_portfolio_cashflows(asset, uow)
        if not flows or (asset.is_active and current_value is None):
            return None
        held = (current_value or 0.0) if asset.is_active else 0.0
        return round(sum(amount for _, amount in flows) + held, 2)
