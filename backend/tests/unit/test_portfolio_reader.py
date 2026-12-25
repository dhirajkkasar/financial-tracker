"""PortfolioReader reads like a UnitOfWork, but once, and it saves nothing."""
from datetime import date

import pytest

from app.models.asset import Asset, AssetClass, AssetType
from app.models.interest_rate import InstrumentType, InterestRate
from app.models.transaction import Transaction, TransactionType
from app.repositories.portfolio_reader import PortfolioReader
from app.repositories.unit_of_work import UnitOfWork


@pytest.fixture
def two_assets(db):
    for i, active in ((1, True), (2, False)):
        db.add(Asset(id=i, name=f"A{i}", asset_type=AssetType.MF, asset_class=AssetClass.EQUITY, is_active=active))
        for n in range(4):      # two on each day: the order of a tie decides which lot is sold first
            db.add(Transaction(txn_id=f"{i}-{n}", asset_id=i, type=TransactionType.BUY, date=date(2024, 1, 1 + n // 2), units=1, amount_inr=-100))
    db.commit()


def test_rows_come_in_the_same_order(db, two_assets):
    with PortfolioReader(db) as reader:
        reader.assets.list()
        for i in (1, 2):
            assert [t.id for t in reader.transactions.list_by_asset(i)] == [t.id for t in UnitOfWork(db).transactions.list_by_asset(i)]


def test_open_and_closed_holdings_are_told_apart(db, two_assets):
    with PortfolioReader(db) as reader:
        assert [a.id for a in reader.assets.list(active=None)] == [1, 2]
        assert [a.id for a in reader.assets.list(active=True)] == [1]
        assert [a.id for a in reader.assets.list(active=False)] == [2]
        assert reader.assets.list(member_ids=[]) == []


def test_an_unknown_asset_has_nothing(db):
    with PortfolioReader(db) as reader:
        assert reader.assets.get_by_id(99) is None
        assert (reader.transactions.list_by_asset(99), reader.valuations.list_by_asset(99)) == ([], [])
        assert (reader.price_cache.get_by_asset_id(99), reader.fd.get_by_asset_id(99)) == (None, None)


def test_a_caller_cannot_change_what_the_next_one_gets(db, two_assets):
    with PortfolioReader(db) as reader:
        reader.transactions.list_by_asset(1).clear()
        assert len(reader.transactions.list_by_asset(1)) == 4


def test_it_does_not_commit(db, two_assets):
    db.add(Asset(id=3, name="Unsaved", asset_type=AssetType.MF, asset_class=AssetClass.EQUITY))
    db.flush()
    with PortfolioReader(db) as reader:
        reader.assets.list()
    db.rollback()
    assert UnitOfWork(db).assets.get_by_id(3) is None


@pytest.mark.parametrize("repo", ["assets", "transactions", "valuations", "price_cache", "fd", "interest_rates"])
def test_it_offers_no_way_to_write(db, repo):
    stored = getattr(PortfolioReader(db), repo)
    assert not [n for n in ("create", "update", "delete", "upsert", "soft_delete") if hasattr(stored, n)]


@pytest.mark.parametrize("when", [date(2019, 1, 1), date(2020, 4, 1), date(2021, 3, 31), date(2021, 4, 1), date(2030, 1, 1)])
def test_the_rate_of_a_day_is_the_stored_one(db, when):
    db.add_all([InterestRate(instrument=InstrumentType.EPF, rate_pct=8.5, effective_from=date(2020, 4, 1), effective_to=date(2021, 3, 31), fy_label="a"),
                InterestRate(instrument=InstrumentType.EPF, rate_pct=8.1, effective_from=date(2021, 4, 1), effective_to=None, fy_label="b"),
                InterestRate(instrument=InstrumentType.PPF, rate_pct=7.1, effective_from=date(2018, 4, 1), effective_to=None, fy_label="c")])
    db.commit()
    with PortfolioReader(db) as reader:
        assert reader.interest_rates.get_applicable(InstrumentType.EPF, when) == UnitOfWork(db).interest_rates.get_applicable(InstrumentType.EPF, when)
