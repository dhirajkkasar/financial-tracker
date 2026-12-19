from datetime import date
from types import SimpleNamespace as NS

from app.services.returns.strategies.asset_types.ppf import PPFStrategy


def test_ppf_interest_is_not_counted_as_a_second_inflow():
    def t(kind, rupees):
        return NS(date=date(2025, 1, 1), type=NS(value=kind), amount_inr=rupees * 100)
    uow = NS(transactions=NS(list_by_asset=lambda _id: [
        t("CONTRIBUTION", -1000), t("INTEREST", 80), t("WITHDRAWAL", 300)]))
    flows = PPFStrategy().build_cashflows(NS(id=1), uow)
    assert [a for _, a in flows] == [1000, -300]     # balance already contains the interest
