"""
RDStrategy — invested = sum of monthly installments (CONTRIBUTION txns),
             current_value = rd formula for elapsed months.
"""
import calendar
from datetime import date as date_cls
from typing import Optional

from app.engine.fd_engine import compute_rd_maturity, _calendar_months
from app.engine.returns import compute_xirr
from app.repositories.unit_of_work import UnitOfWork
from app.schemas.responses.returns import AssetReturnsResponse
from app.services.returns.strategies.base import register_strategy
from app.services.returns.strategies.valuation_based import ValuationBasedStrategy


@register_strategy("RD")
class RDStrategy(ValuationBasedStrategy):

    def get_invested_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        fd_detail = uow.fd.get_by_asset_id(asset.id)
        if fd_detail is None:
            return super().get_invested_value(asset, uow)
        total_months = _calendar_months(fd_detail.start_date, fd_detail.maturity_date)
        elapsed = _calendar_months(fd_detail.start_date, date_cls.today())
        elapsed = max(0, min(elapsed, total_months))
        return elapsed * (fd_detail.principal_amount / 100.0)

    def get_current_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        fd_detail = uow.fd.get_by_asset_id(asset.id)
        if fd_detail is None:
            return None
        if fd_detail.is_matured and fd_detail.maturity_amount is not None:
            return fd_detail.maturity_amount / 100.0
        principal_inr = fd_detail.principal_amount / 100.0
        total_months = _calendar_months(fd_detail.start_date, fd_detail.maturity_date)
        elapsed = _calendar_months(fd_detail.start_date, date_cls.today())
        elapsed = max(0, min(elapsed, total_months))
        return compute_rd_maturity(principal_inr, fd_detail.interest_rate_pct, elapsed)

    @staticmethod
    def _installments(fd, count: int) -> list[tuple[date_cls, float]]:
        """The first `count` monthly installments, on the start date's day of the month."""
        amount = fd.principal_amount / 100.0
        flows = []
        for i in range(count):
            raw_month = fd.start_date.month + i
            year = fd.start_date.year + (raw_month - 1) // 12
            month = ((raw_month - 1) % 12) + 1
            day = min(fd.start_date.day, calendar.monthrange(year, month)[1])
            flows.append((date_cls(year, month, day), -amount))
        return flows

    def get_portfolio_cashflows(self, asset, uow: UnitOfWork):
        """Installments paid so far (only the first is stored as a transaction) + maturity if closed."""
        fd = uow.fd.get_by_asset_id(asset.id)
        if fd is None:
            return super().get_portfolio_cashflows(asset, uow)
        total = _calendar_months(fd.start_date, fd.maturity_date)
        if asset.is_active:
            paid = max(0, min(_calendar_months(fd.start_date, date_cls.today()), total))
            return self._installments(fd, paid)
        payout = (fd.maturity_amount / 100.0 if fd.maturity_amount is not None
                  else compute_rd_maturity(fd.principal_amount / 100.0, fd.interest_rate_pct, total))
        return self._installments(fd, total) + [(fd.maturity_date, payout)]

    def build_cashflows(self, asset, uow: UnitOfWork):
        """XIRR: monthly installments as outflows + maturity_amount as terminal inflow."""
        fd = uow.fd.get_by_asset_id(asset.id)
        if fd is None:
            return []
        return self._installments(fd, _calendar_months(fd.start_date, fd.maturity_date)) + [(fd.maturity_date, self._maturity_inr(fd))]

    @staticmethod
    def _maturity_inr(fd) -> float:
        if fd.is_matured and fd.maturity_amount is not None:
            return fd.maturity_amount / 100.0
        return compute_rd_maturity(fd.principal_amount / 100.0, fd.interest_rate_pct,
                                   _calendar_months(fd.start_date, fd.maturity_date))

    def compute(self, asset, uow: UnitOfWork) -> AssetReturnsResponse:
        """Use build_cashflows directly — the maturity terminal is already included."""
        fd = uow.fd.get_by_asset_id(asset.id)
        invested = self.get_invested_value(asset, uow)
        current = self.get_current_value(asset, uow)
        cashflows = self.build_cashflows(asset, uow)
        xirr = compute_xirr(cashflows) if len(cashflows) >= 2 else None
        pnl = (current - invested) if (current is not None and invested is not None) else None
        pnl_pct = (pnl / invested * 100) if (pnl is not None and invested and invested > 0) else None
        return AssetReturnsResponse(
            asset_id=asset.id,
            asset_name=asset.name,
            asset_type=asset.asset_type.value,
            is_active=asset.is_active,
            invested=invested,
            current_value=current,
            current_pnl=pnl,
            current_pnl_pct=pnl_pct,
            alltime_pnl=self.get_alltime_pnl(asset, uow, current),
            xirr=xirr,
            maturity_amount=self._maturity_inr(fd) if fd else None,
            days_to_maturity=max(0, (fd.maturity_date - date_cls.today()).days) if fd else None,
        )
