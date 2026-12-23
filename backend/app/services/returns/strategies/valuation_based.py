"""
ValuationBasedStrategy — current_value = latest Valuation entry (manual passbook).

Used for PPF and REAL_ESTATE. Subclasses override get_current_value() for FD/RD.
"""
from __future__ import annotations

from typing import Optional

from app.engine.returns import EXCLUDED_TYPES
from app.repositories.unit_of_work import UnitOfWork
from app.schemas.responses.returns import AssetReturnsResponse
from app.services.returns.strategies.base import AssetReturnsStrategy


class ValuationBasedStrategy(AssetReturnsStrategy):
    """
    Intermediate: current_value = latest Valuation.value_inr.

    If no Valuation exists, current_value is None and xirr is None.
    """

    def _transactions(self, asset, uow: UnitOfWork) -> list:
        """The rows that count as the investor's money in this holding."""
        return uow.transactions.list_by_asset(asset.id)

    def get_current_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        valuations = uow.valuations.list_by_asset(asset.id)
        if not valuations:
            return None
        latest = sorted(valuations, key=lambda v: v.date, reverse=True)[0]
        return latest.value_inr / 100  # paise → INR

    def compute(self, asset, uow: UnitOfWork) -> AssetReturnsResponse:
        base = super().compute(asset, uow)
        base = base.model_copy(update={"alltime_pnl": self.get_alltime_pnl(asset, uow, base.current_value)})
        if base.current_value is None:
            return base.model_copy(update={
                "message": "No valuation entry found. Add one via /assets/{id}/valuations.",
            })
        return base

    def get_portfolio_cashflows(self, asset, uow: UnitOfWork):
        """
        Money the investor paid in or took out. Interest stays out: it accumulates inside
        the account and is already in current_value (or in the closing amount below).

        A closed asset needs its exit in the list, or its purchases would be orphaned
        outflows: a recorded sale/withdrawal is used as is, otherwise the closing amount
        from _closing_cashflow(). With neither, the asset is left out ([]).
        """
        flows = [
            (t.date, t.amount_inr / 100.0)
            for t in self._transactions(asset, uow)
            if t.type.value != "INTEREST" and t.type.value not in EXCLUDED_TYPES
        ]
        if asset.is_active or any(amount > 0 for _, amount in flows):
            return flows
        closing = self._closing_cashflow(asset, uow)
        return flows + [closing] if closing else []

    def _closing_cashflow(self, asset, uow: UnitOfWork):
        """(date, amount) received when the asset closed: the last valuation on record."""
        valuations = uow.valuations.list_by_asset(asset.id)
        if not valuations:
            return None
        last = max(valuations, key=lambda v: v.date)
        return (last.date, last.value_inr / 100.0)
