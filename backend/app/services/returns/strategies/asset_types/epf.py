"""
EPFStrategy — invested = CONTRIBUTIONs of employee and employer.
              current_value = invested + interest − withdrawals, clamped ≥ 0.

The pension share (EPS) is left out of everything: it buys a pension that depends on salary and years of service, it
earns no interest and is no balance to withdraw. compute() reports its total as pension_contributed, for the EPF page.
"""
from typing import Optional

from app.engine.ppf_epf_engine import is_pension
from app.engine.returns import OUTFLOW_TYPES
from app.repositories.unit_of_work import UnitOfWork
from app.schemas.responses.returns import AssetReturnsResponse
from app.services.returns.strategies.base import register_strategy
from app.services.returns.strategies.valuation_based import ValuationBasedStrategy


@register_strategy("EPF")
class EPFStrategy(ValuationBasedStrategy):

    def _transactions(self, asset, uow: UnitOfWork) -> list:
        return [t for t in super()._transactions(asset, uow) if not is_pension(t.notes)]

    def compute(self, asset, uow: UnitOfWork) -> AssetReturnsResponse:
        pension = sum(abs(t.amount_inr) / 100 for t in uow.transactions.list_by_asset(asset.id)
                      if t.type.value == "CONTRIBUTION" and is_pension(t.notes))
        return super().compute(asset, uow).model_copy(update={"pension_contributed": pension or None})

    def get_invested_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        return sum(abs(t.amount_inr / 100) for t in self._transactions(asset, uow) if t.type.value == "CONTRIBUTION")

    def get_current_value(self, asset, uow: UnitOfWork) -> Optional[float]:
        invested = self.get_invested_value(asset, uow)
        if not invested:
            return None  # no contributions — can't compute current value
        txns = self._transactions(asset, uow)
        interest = sum(t.amount_inr / 100 for t in txns if t.type.value == "INTEREST")
        withdrawals = sum(
            abs(t.amount_inr / 100)
            for t in txns
            if t.type.value in ("WITHDRAWAL", "TRANSFER")
        )
        return round(max(0.0, invested + interest - withdrawals), 2)

    def build_cashflows(self, asset, uow: UnitOfWork):
        """
        XIRR cashflows: only CONTRIBUTION outflows.

        INTEREST accumulates inside the EPF account — it is NOT a cash inflow to the
        investor until withdrawal. The terminal inflow (current_value = invested +
        interest) is appended by base.compute() so XIRR is still computed correctly.
        """
        return [
            (t.date, -(t.amount_inr / 100))
            for t in self._transactions(asset, uow)
            if t.type.value in OUTFLOW_TYPES
        ]
