"""
PortfolioReader — the repositories of a UnitOfWork for working figures out, reading each table once.

A strategy asks for the rows of one asset at a time, several times over. The first such question loads the rows of
every asset listed so far; the rest are answered from memory. Assets that were not listed are not read.

It is for reading only. It never commits: a commit makes SQLAlchemy fetch every row again, one by one. Do not write
while one is in use, and do not keep it longer than one answer: it does not see later changes.
"""
from __future__ import annotations

from datetime import date
from typing import Optional

from sqlalchemy.orm import Session, selectinload

from app.models.asset import Asset
from app.models.fd_detail import FDDetail
from app.models.goal import Goal, GoalAllocation
from app.models.interest_rate import InstrumentType, InterestRate
from app.models.price_cache import PriceCache
from app.models.transaction import Transaction
from app.models.valuation import Valuation
from app.repositories.interest_rate_repo import InterestRateRepository
from app.repositories.unit_of_work import UnitOfWork


class _Assets:
    def __init__(self, db: Session):
        self._db = db
        self._lists: dict[Optional[tuple[int, ...]], list[Asset]] = {}
        self.known: dict[int, Asset] = {}

    def add(self, assets: list[Asset]) -> None:
        self.known.update((a.id, a) for a in assets)

    def get_by_id(self, asset_id: int) -> Optional[Asset]:
        if asset_id not in self.known:
            self.add(self._db.query(Asset).filter(Asset.id == asset_id).all())
        return self.known.get(asset_id)

    def list(self, active: Optional[bool] = None, member_ids: Optional[list[int]] = None) -> list[Asset]:
        whose = None if member_ids is None else tuple(member_ids)
        if whose not in self._lists:
            query = self._db.query(Asset)
            if whose is not None:
                query = query.filter(Asset.member_id.in_(whose))
            self._lists[whose] = query.order_by(Asset.id).all()
            self.add(self._lists[whose])
        return [a for a in self._lists[whose] if active is None or a.is_active == active]


class _Rows:
    """The rows of one table by asset. `order` includes the ID, so that rows of one day keep the order the
    repositories give them: it decides which lot is sold first."""

    def __init__(self, db: Session, assets: _Assets, model, *order):
        self._db, self._assets, self._model, self._order = db, assets, model, order
        self._rows: dict[int, list] = {}

    def _of(self, asset_id: int) -> list:
        if asset_id not in self._rows:
            wanted = list({asset_id, *self._assets.known} - self._rows.keys())
            self._rows.update((i, []) for i in wanted)
            for row in self._db.query(self._model).filter(self._model.asset_id.in_(wanted)).order_by(*self._order):
                self._rows[row.asset_id].append(row)
        return self._rows[asset_id]


class _Many(_Rows):
    def list_by_asset(self, asset_id: int) -> list:
        return list(self._of(asset_id))


class _One(_Rows):
    def get_by_asset_id(self, asset_id: int):
        return next(iter(self._of(asset_id)), None)


class _InterestRates:
    def __init__(self, db: Session):
        self._stored = InterestRateRepository(db)
        self._rates: dict[InstrumentType, list[InterestRate]] = {}

    def get_applicable(self, instrument: InstrumentType, on_date: date) -> Optional[InterestRate]:
        if instrument not in self._rates:
            self._rates[instrument] = self._stored.list_all(instrument)      # latest first
        return next((r for r in self._rates[instrument]
                     if r.effective_from <= on_date and (r.effective_to is None or r.effective_to >= on_date)), None)


class _Goals:
    """Goals with their shares and the holdings behind them."""

    def __init__(self, db: Session, assets: _Assets):
        self._db, self._assets = db, assets

    def _load(self, *which) -> list[Goal]:
        goals = (self._db.query(Goal).filter(*which).order_by(Goal.id)
                 .options(selectinload(Goal.allocations).selectinload(GoalAllocation.asset)).all())
        self._assets.add([a.asset for g in goals for a in g.allocations])
        return goals

    def list_all(self) -> list[Goal]:
        return self._load()

    def get_by_id(self, goal_id: int) -> Optional[Goal]:
        return next(iter(self._load(Goal.id == goal_id)), None)


class PortfolioReader(UnitOfWork):
    """Takes the place of a UnitOfWork where figures are worked out. Tables without a line here are read as usual."""

    def __init__(self, session: Session):
        super().__init__(session)
        self.assets = _Assets(session)
        self.transactions = _Many(session, self.assets, Transaction, Transaction.date.desc(), Transaction.id.desc())
        self.valuations = _Many(session, self.assets, Valuation, Valuation.date.desc(), Valuation.id)
        self.price_cache = _One(session, self.assets, PriceCache, PriceCache.id)
        self.fd = _One(session, self.assets, FDDetail, FDDetail.id)
        self.interest_rates = _InterestRates(session)
        self.goals = _Goals(session, self.assets)

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        """Nothing to save, and nothing of the caller's to undo."""
