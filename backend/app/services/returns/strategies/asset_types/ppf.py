from app.engine.returns import EXCLUDED_TYPES
from app.repositories.unit_of_work import UnitOfWork
from app.services.returns.strategies.base import register_strategy
from app.services.returns.strategies.valuation_based import ValuationBasedStrategy


@register_strategy("PPF")
class PPFStrategy(ValuationBasedStrategy):

    def build_cashflows(self, asset, uow: UnitOfWork):
        """Contributions and withdrawals only.

        Yearly interest stays in the account and is already in the balance that
        compute() adds as the terminal inflow; counting it here would double it.
        """
        return [
            (t.date, -(t.amount_inr / 100))
            for t in uow.transactions.list_by_asset(asset.id)
            if t.type.value != "INTEREST" and t.type.value not in EXCLUDED_TYPES
        ]
