"""
Row-level recording and restoring of holdings data.

ChangeTracker watches everything a session writes to the tables that make up a holding,
whichever service wrote it, and reports each row's state before and after.
"""
from __future__ import annotations

import enum
from dataclasses import dataclass
from datetime import date, datetime
from typing import Optional

from sqlalchemy import delete, event, insert, select, update
from sqlalchemy.orm import Session

from app.models.asset import Asset
from app.models.cas_snapshot import CasSnapshot
from app.models.fd_detail import FDDetail
from app.models.goal import GoalAllocation
from app.models.price_cache import PriceCache
from app.models.transaction import Transaction
from app.models.valuation import Valuation

# Parents first: rows are restored in this order and removed in reverse.
_TABLES = {m.__tablename__: m.__table__ for m in (Asset, Transaction, Valuation, CasSnapshot, FDDetail)}


@dataclass(frozen=True)
class RowChange:
    table_name: str
    row_id: int
    asset_id: int
    before: Optional[dict]
    after: Optional[dict]


def _to_json(value):
    if isinstance(value, enum.Enum):
        return value.name
    return value.isoformat() if isinstance(value, date) else value      # datetime is a date


def _from_json(column, value):
    if value is None:
        return None
    kind = column.type.python_type
    if isinstance(kind, type) and issubclass(kind, enum.Enum):
        return kind[value]
    return kind.fromisoformat(value) if kind in (date, datetime) else value


def _read(db: Session, table_name: str, row_id: int) -> Optional[dict]:
    table = _TABLES[table_name]
    row = db.connection().execute(select(table).where(table.c.id == row_id)).mappings().first()
    return {k: _to_json(v) for k, v in row.items()} if row else None


class ChangeTracker:
    """Use as a context manager around the writes; call changes() before leaving it."""

    def __init__(self, db: Session):
        self._db = db
        self._before: dict[tuple[str, int], Optional[dict]] = {}
        self._new: list = []

    def __enter__(self) -> "ChangeTracker":
        event.listen(self._db, "before_flush", self._before_flush)
        event.listen(self._db, "after_flush", self._after_flush)
        return self

    def __exit__(self, *_exc) -> None:
        event.remove(self._db, "before_flush", self._before_flush)
        event.remove(self._db, "after_flush", self._after_flush)

    def _before_flush(self, db, _context, _instances) -> None:
        for obj in [*db.dirty, *db.deleted]:
            key = (obj.__tablename__, obj.id)
            if key[0] in _TABLES and key not in self._before:
                self._before[key] = _read(db, *key)     # the database still holds the old row
        self._new = [obj for obj in db.new if obj.__tablename__ in _TABLES]

    def _after_flush(self, _db, _context) -> None:
        for obj in self._new:
            self._before.setdefault((obj.__tablename__, obj.id), None)
        self._new = []

    def changes(self) -> list[RowChange]:
        self._db.flush()
        found = []
        for (table_name, row_id), before in self._before.items():
            after = _read(self._db, table_name, row_id)
            if before != after:
                row = after or before
                asset_id = row_id if table_name == Asset.__tablename__ else row["asset_id"]
                found.append(RowChange(table_name, row_id, asset_id, before, after))
        return found


def conflicts(db: Session, changes: list) -> bool:
    """True if any row is no longer as the import left it, or a new holding is in use."""
    db.flush()
    if any(_read(db, c.table_name, c.row_id) != c.after for c in changes):
        return True
    created = {(c.table_name, c.row_id) for c in changes if c.before is None}
    new_assets = [row_id for table_name, row_id in created if table_name == Asset.__tablename__]
    if not new_assets:
        return False
    for name, table in _TABLES.items():
        if name != Asset.__tablename__:
            ids = db.connection().scalars(select(table.c.id).where(table.c.asset_id.in_(new_assets)))
            if any((name, row_id) not in created for row_id in ids):
                return True
    return db.query(GoalAllocation).filter(GoalAllocation.asset_id.in_(new_assets)).first() is not None


def restore(db: Session, changes: list) -> None:
    """Put every row back as it was before. Call conflicts() first."""
    conn = db.connection()
    by_table = {name: [c for c in changes if c.table_name == name] for name in _TABLES}
    new_assets = [c.row_id for c in by_table[Asset.__tablename__] if c.before is None]
    if new_assets:      # a cached price is only a lookup result
        conn.execute(delete(PriceCache.__table__).where(PriceCache.asset_id.in_(new_assets)))
    # Remove first, so that a restored row can take back its unique transaction ID.
    for name in reversed(_TABLES):
        for c in by_table[name]:
            if c.before is None:
                conn.execute(delete(_TABLES[name]).where(_TABLES[name].c.id == c.row_id))
    for name, table in _TABLES.items():
        for c in by_table[name]:
            if c.before is None:
                continue
            values = {k: _from_json(table.c[k], v) for k, v in c.before.items()}
            if c.after is None:
                conn.execute(insert(table).values(**values))
            else:
                conn.execute(update(table).where(table.c.id == c.row_id).values(**values))
    db.expire_all()
