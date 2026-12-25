"""The pages that value holdings read each table a fixed number of times, however many holdings there are."""
from datetime import date, datetime

import pytest
from sqlalchemy import event

from app.api import dependencies
from app.models.asset import Asset, AssetClass, AssetType
from app.models.fd_detail import CompoundingType, FDDetail, FDType
from app.models.goal import Goal, GoalAllocation
from app.models.interest_rate import InstrumentType, InterestRate
from app.models.member import Member
from app.models.snapshot import PortfolioSnapshot
from app.models.price_cache import PriceCache
from app.models.transaction import Transaction, TransactionType as T
from app.models.valuation import Valuation
from app.repositories.portfolio_reader import PortfolioReader
from app.repositories.unit_of_work import UnitOfWork
from app.services.goal_service import GoalService
from app.services.returns.portfolio_returns_service import PortfolioReturnsService
from app.services.returns.strategies.registry import DefaultReturnsStrategyRegistry
from app.services.tax_service import TaxService

# address → the most queries it may take
LIMITS = {
    "/returns/holdings": 6,
    "/returns/breakdown": 6,
    "/overview/allocation": 8,
    "/overview/gainers": 6,
    "/snapshots": 7,
    "/goals": 7,
    "/tax/harvest-opportunities?member_id=1": 11,
}


def _hold(db, name, kind, cls, rows, active=True) -> Asset:
    asset = Asset(member_id=1, name=name, identifier=name, asset_type=kind, asset_class=cls, is_active=active)
    db.add(asset)
    db.flush()
    for i, (type_, when, units, paise, notes) in enumerate(rows):
        db.add(Transaction(txn_id=f"{name}-{i}", asset_id=asset.id, type=type_, date=when, units=units,
                           price_per_unit=abs(paise) / 100 / units if units else None, amount_inr=paise, notes=notes))
    return asset


def _add_holdings(db, goals, start, count):
    for n in range(start, start + count):
        fund = _hold(db, f"INF{n:09d}", AssetType.MF, AssetClass.EQUITY, [
            (T.SIP, date(2023, 5, 1), 100, -1_000_000, None), (T.SIP, date(2024, 5, 1), 50, -900_000 - n * 100, None),
            (T.REDEMPTION, date(2025, 6, 1), 30, 500_000, None), (T.DIVIDEND, date(2025, 7, 1), None, 10_000, None)])
        loser = _hold(db, f"LOSS{n}", AssetType.STOCK_IN, AssetClass.EQUITY, [(T.BUY, date(2024, 1, 1), 10, -500_000, None)])
        db.add_all([PriceCache(asset_id=fund.id, price_inr=15_000, fetched_at=datetime(2025, 1, 1)),
                    PriceCache(asset_id=loser.id, price_inr=20_000, fetched_at=datetime(2025, 1, 1))])
        _hold(db, f"SOLD{n}", AssetType.STOCK_IN, AssetClass.EQUITY, [
            (T.BUY, date(2022, 1, 3), 10, -100_000, None), (T.SELL, date(2023, 1, 3), 10, 150_000, None)], active=False)
        deposit = _hold(db, f"FD{n}", AssetType.FD, AssetClass.DEBT, [(T.CONTRIBUTION, date(2025, 1, 1), None, -10_000_000, None)])
        db.add(FDDetail(asset_id=deposit.id, bank="B", fd_type=FDType.FD, principal_amount=10_000_000, interest_rate_pct=7.0,
                        compounding=CompoundingType.QUARTERLY, start_date=date(2025, 1, 1), maturity_date=date(2099, 1, 1)))
        ppf = _hold(db, f"PPF{n}", AssetType.PPF, AssetClass.DEBT, [(T.CONTRIBUTION, date(2024, 4, 5), None, -5_000_000, None)])
        db.add(Valuation(asset_id=ppf.id, date=date(2025, 4, 1), value_inr=5_300_000))
        _hold(db, f"EPF{n}", AssetType.EPF, AssetClass.DEBT, [
            (T.CONTRIBUTION, date(2024, 5, 1), None, -3_000_000, "Employee Share"),
            (T.INTEREST, date(2025, 3, 31), None, 200_000, "Employee Interest")])
        for goal in goals:
            db.add(GoalAllocation(goal_id=goal, asset_id=fund.id, allocation_pct=50))
        db.add(GoalAllocation(goal_id=goals[0], asset_id=ppf.id, allocation_pct=100))
    db.commit()


@pytest.fixture
def household(client, db):
    """Two of every kind of holding, and a way to add more."""
    db.add(Member(id=1, pan="ABCPE1234F", name="Asha"))
    goals = [Goal(name=n, target_amount_inr=100_000_000, target_date=date(2040, 1, 1)) for n in ("House", "College")]
    db.add_all([*goals, PortfolioSnapshot(member_id=1, date=date(2099, 1, 1), total_value_paise=1_000_000, breakdown_json="{}")])
    db.query(InterestRate).delete()
    db.add_all(InterestRate(instrument=InstrumentType.EPF, rate_pct=8.25, effective_from=date(y, 4, 1),
                            effective_to=date(y + 1, 3, 31), fy_label=str(y)) for y in range(2015, date.today().year + 1))
    db.flush()
    goals = [g.id for g in goals]
    _add_holdings(db, goals, 0, 2)
    return lambda count: _add_holdings(db, goals, 2, count)


def _queries(client, db, address) -> int:
    seen = []
    note = lambda conn, cursor, statement, *_: seen.append(statement)
    engine = db.get_bind()
    db.expunge_all()            # as a request does: a session with nothing in it
    event.listen(engine, "before_cursor_execute", note)
    try:
        assert client.get(address).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", note)
    return len(seen)


@pytest.mark.parametrize("address", LIMITS)
def test_more_holdings_do_not_mean_more_queries(client, db, household, address):
    few = _queries(client, db, address)
    household(6)
    many = _queries(client, db, address)
    assert (few, many) == (few, few)
    assert many <= LIMITS[address]


def test_one_holding_does_not_read_the_others(client, db, household):
    db.expunge_all()
    with PortfolioReader(db) as reader:
        assert reader.assets.get_by_id(1).id == 1
        assert {t.asset_id for t in reader.transactions.list_by_asset(1)} == {1}
        assert {type(o).__name__ for o in db.identity_map.values()} == {"Asset", "Transaction"}
        assert {o.asset_id for o in db.identity_map.values() if isinstance(o, Transaction)} == {1}


def _figures(db, read):
    returns = PortfolioReturnsService(db, DefaultReturnsStrategyRegistry(), read)
    uow = lambda: UnitOfWork(db)
    goals = GoalService(uow, returns, read)
    tax = TaxService(uow, dependencies._tax_resolver, read)
    return {
        "holdings": returns.get_holdings(), "one type": returns.get_holdings(["MF"]), "breakdown": returns.get_breakdown([1]),
        "overview": returns.get_overview(), "allocation": returns.get_allocation(), "gainers": returns.get_gainers(),
        "history": returns.tracked_holdings() and [(h.cashflows) for h in returns.tracked_holdings()],
        "one": [returns.get_asset_returns(i) for i in range(1, 13)], "lots": [returns.get_asset_lots(i) for i in range(1, 13)],
        "goals": goals.list_goals(), "goal": goals.get_goal(1), "projection": goals.try_projection(1, 100.0, 9.0),
        "harvest": tax.get_harvest_opportunities(1), "unrealised": tax.get_unrealised_summary(1),
        "summary": tax.get_tax_summary("2025-26", 1),
    }


def test_the_reader_gives_the_same_figures_as_reading_one_by_one(db, household):
    each, together = _figures(db, None), _figures(db, lambda: PortfolioReader(db))
    assert each["harvest"]["opportunities"] and each["harvest"]["profit"]["opportunities"] and each["goals"][0].current_value_inr
    for name, expected in each.items():
        assert together[name] == expected, name
