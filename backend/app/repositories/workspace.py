"""The database an import runs against: the real one, or a throwaway copy to try it on."""
from __future__ import annotations

from contextlib import contextmanager
from typing import Callable, ContextManager, Protocol

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.repositories.unit_of_work import IUnitOfWorkFactory, UnitOfWork


class IWorkspace(Protocol):
    uow_factory: IUnitOfWorkFactory
    orchestrator: object

    def copy(self) -> ContextManager["IWorkspace"]:
        """Everything as it is now, in memory. Changes to it are lost."""
        ...


class Workspace:
    def __init__(self, db: Session, make_orchestrator: Callable):
        self._db = db
        self._make_orchestrator = make_orchestrator
        self.uow_factory = lambda: UnitOfWork(db)
        self.orchestrator = make_orchestrator(db)

    @contextmanager
    def copy(self):
        if self._db.get_bind().dialect.name != "sqlite":
            raise NotImplementedError("Trying an import on a copy needs SQLite.")
        engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        try:
            target = engine.raw_connection()
            self._db.connection().connection.driver_connection.backup(target.driver_connection)
            target.close()
            session = sessionmaker(bind=engine, autoflush=False)()
            try:
                yield Workspace(session, self._make_orchestrator)
            finally:
                session.close()
        finally:
            engine.dispose()
