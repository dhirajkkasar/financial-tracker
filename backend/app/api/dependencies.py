"""
Central dependency wiring for FastAPI routes.

All concrete service instantiation lives here.
Routes import factory functions from this module and use them with Depends().

Rule: No route file should contain `db: Session = Depends(get_db)` directly
after migration. All data access goes through a service factory from this file.
"""
import logging
import os
from datetime import datetime
from typing import Callable, Optional

from fastapi import Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.services.notifier import INotifier, MacNotifier, NullNotifier
from app.services.scheduler import Scheduler
from app.schemas.inbox import CheckResponse
from app.services.inbox.summary import GmailSender, ISender, MonthlySummary, check_and_report
from app.importers.pipeline import ImportPipeline
from app.importers.registry import ImporterRegistry
from app.repositories.local_backup import IBackup, LocalBackup
from app.repositories.portfolio_reader import PortfolioReader
from app.repositories.workspace import Workspace
from app.repositories.unit_of_work import UnitOfWork, IUnitOfWorkFactory
from app.services.inbox.check_service import StatementCheckService
from app.services.event_bus import SyncEventBus
from app.services.imports.batch_service import ImportBatchService
from app.services.imports.deduplicator import DBDeduplicator
from app.services.imports.orchestrator import ImportOrchestrator
from app.services.entry_rules import EntryRules
from app.services.foreign_market_data import ForeignMarketData
from app.services.sbi_rates import SbiMonthlyRates
from app.services.imports.file_import_service import FileImportService
from app.services.imports.post_processors.fd import FDPostProcessor
from app.services.imports.post_processors.stock import StockPostProcessor
from app.services.imports.post_processors.mf import MFPostProcessor
from app.services.imports.post_processors.ppf import PPFPostProcessor
from app.services.imports.post_processors.epf import EPFPostProcessor
from app.services.imports.preview_store import PreviewStore
from app.services.inbox.inbox_service import InboxService
from app.services.inbox.mailbox import ADDRESS, APP_PASSWORD, GmailMailbox, IMailbox
from app.services.inbox.secret_store import ISecretStore, KeychainSecretStore

# ---------------------------------------------------------------------------
# Core: UnitOfWork factory
# ---------------------------------------------------------------------------

def get_uow_factory(db: Session = Depends(get_db)) -> IUnitOfWorkFactory:
    """Provide a callable that creates a UnitOfWork bound to the request session."""
    return lambda: UnitOfWork(db)


# ---------------------------------------------------------------------------
# Import orchestrator singletons (TTL-based store, stateless bus)
# ---------------------------------------------------------------------------

logger = logging.getLogger(__name__)
_preview_store = PreviewStore(ttl_minutes=15)
_event_bus = SyncEventBus()

# Wire corp actions handler when corp_actions_service is available
# (Plan 4 adds: _event_bus.subscribe(ImportCompletedEvent, corp_actions_svc.on_import_completed))

_sbi_rates = SbiMonthlyRates(ForeignMarketData())      # keeps the rates for an hour


def get_import_orchestrator(db: Session = Depends(get_db)) -> ImportOrchestrator:
    uow_factory = lambda: UnitOfWork(db)
    txn_repo = UnitOfWork(db).transactions  # for deduplication check

    pipeline = ImportPipeline(
        registry=ImporterRegistry(),
        deduplicator=DBDeduplicator(txn_repo),
    )

    return ImportOrchestrator(
        uow_factory=uow_factory,
        pipeline=pipeline,
        preview_store=_preview_store,
        post_processors=[StockPostProcessor(), MFPostProcessor(), PPFPostProcessor(), EPFPostProcessor(), FDPostProcessor()],
        event_bus=_event_bus,
        record_batches=True,
        usd_rates=_sbi_rates,
    )


def get_secret_store() -> ISecretStore:
    return KeychainSecretStore()


def get_mailbox(secrets: ISecretStore = Depends(get_secret_store)) -> IMailbox:
    return GmailMailbox(secrets)


def get_inbox_service(
    db: Session = Depends(get_db),
    secrets: ISecretStore = Depends(get_secret_store),
    mailbox: IMailbox = Depends(get_mailbox),
) -> InboxService:
    return InboxService(uow_factory=lambda: UnitOfWork(db), secrets=secrets, mailbox=mailbox)


def get_backup(db: Session = Depends(get_db)) -> IBackup:
    return LocalBackup(db)


def get_notifier() -> INotifier:
    """Mac notifications only for the server that runs the schedule, so development and tests stay quiet."""
    return MacNotifier() if os.getenv("INBOX_SYNC_ENABLED", "0") == "1" else NullNotifier()


def fill_epf_months(db: Session) -> None:
    """The recurring EPF contribution, where it is enabled. A failure must not stop what runs after it."""
    if os.getenv("EPF_AUTOFILL_ON_STARTUP", "0") != "1":
        return
    try:
        EPFAutoContribService(db).backfill_missing_contributions()
    except Exception as exc:
        db.rollback()
        logger.warning("EPF auto-fill failed: %s", exc)


def get_statement_check_service(
    db: Session = Depends(get_db),
    inbox: InboxService = Depends(get_inbox_service),
    backup: IBackup = Depends(get_backup),
    notifier: INotifier = Depends(get_notifier),
) -> StatementCheckService:
    def after_save():
        fill_epf_months(db)
        return SnapshotService(db, lambda: PortfolioReader(db)).take_snapshot()

    return StatementCheckService(inbox=inbox, workspace=Workspace(db, get_import_orchestrator), backup=backup,
                                 after_save=after_save, notifier=notifier)


def drive_backup() -> Optional[Callable[[], object]]:
    """The Google Drive backup, once `fintrack backup` has signed in. `backup` is a script beside the app."""
    import backup
    return backup.backup_unattended if backup.is_set_up() else None


def _scheduler(db: Session, statements, notifier: Optional[INotifier] = None, backup=None) -> Scheduler:
    def prices():
        fill_epf_months(db)
        PriceService(db).refresh_all()
        return SnapshotService(db, lambda: PortfolioReader(db)).take_snapshot()

    jobs = {"prices": prices, "statements": statements}
    if backup is not None:
        jobs["backup"] = backup
    return Scheduler(lambda: UnitOfWork(db), jobs, datetime.now, notifier)


def get_summary_sender(secrets: ISecretStore = Depends(get_secret_store)) -> ISender:
    return GmailSender(secrets)


def _check_with_email(db: Session, checker: StatementCheckService, sender: ISender,
                      notifier: INotifier) -> Callable[[], CheckResponse]:
    """The statement check with the summary email after it, for the schedule and for Check now."""
    returns = PortfolioReturnsService(db, DefaultReturnsStrategyRegistry(), lambda: PortfolioReader(db))
    summary = MonthlySummary(lambda: UnitOfWork(db), overview=returns.get_overview, breakdown=returns.get_breakdown,
                             missing=lambda: checker.missing(datetime.now()), goals=get_goal_service(db).list_goals, sender=sender)
    return check_and_report(checker.check, summary, notifier)


def build_scheduler(db: Session) -> Scheduler:
    """For the hourly tick, outside a request: prices + today's snapshot, the statement check, the Drive backup."""
    secrets = get_secret_store()
    inbox = get_inbox_service(db, secrets, get_mailbox(secrets))
    notifier = get_notifier()
    checker = get_statement_check_service(db, inbox, get_backup(db), notifier)
    return _scheduler(db, _check_with_email(db, checker, get_summary_sender(secrets), notifier), notifier, drive_backup())


def get_scheduler(db: Session = Depends(get_db),
                  checker: StatementCheckService = Depends(get_statement_check_service),
                  sender: ISender = Depends(get_summary_sender),
                  notifier: INotifier = Depends(get_notifier)) -> Scheduler:
    return _scheduler(db, _check_with_email(db, checker, sender, notifier))


def get_file_import_service(db: Session = Depends(get_db), backup: IBackup = Depends(get_backup)) -> FileImportService:
    return FileImportService(workspace=Workspace(db, get_import_orchestrator), backup=backup)


def get_entry_rules(db: Session = Depends(get_db), secrets: ISecretStore = Depends(get_secret_store)) -> EntryRules:
    return EntryRules(uow_factory=lambda: UnitOfWork(db), off=os.getenv("ALLOW_MANUAL_ENTRY", "0") == "1",
                      mailbox_ready=lambda: bool(secrets.get(ADDRESS) and secrets.get(APP_PASSWORD)))


def get_import_batch_service(db: Session = Depends(get_db)) -> ImportBatchService:
    return ImportBatchService(uow_factory=lambda: UnitOfWork(db))


# ---------------------------------------------------------------------------
# Service factories — Plan 4
# ---------------------------------------------------------------------------

from pathlib import Path

from app.services.asset_service import AssetService
from app.services.transaction_service import TransactionService
from app.services.returns.returns_service import ReturnsService as StrategyReturnsService
from app.services.returns.strategies.registry import DefaultReturnsStrategyRegistry
from app.services.returns.portfolio_returns_service import PortfolioReturnsService
from app.services.goal_service import GoalService
from app.services.valuation_service import ValuationService
from app.services.fd_detail_service import FDDetailService
from app.services.interest_rate_service import InterestRateService
from app.services.important_data_service import ImportantDataService
from app.services.price_service import PriceService
from app.services.epf_auto_contrib_service import EPFAutoContribService
from app.services.snapshot_service import SnapshotService
from app.services.tax_service import TaxService
from app.services.corp_actions_service import CorpActionsService
from app.services.itr_archive import ItrArchive
from app.services.itr_service import ItrService
from app.engine.tax_engine import TaxRuleResolver
from app.services.tax.strategies.base import register_tax_strategy_instance
from app.services.tax.strategies.fifo_base import FifoTaxGainsStrategy
from app.services.tax.strategies.real_estate import RealEstateTaxGainsStrategy
from app.services.tax.strategies.accrued_interest import AccruedInterestTaxGainsStrategy
from app.services.tax.strategies.sgb import SGBTaxGainsStrategy
from app.services.tax.strategies.rsu import RSUTaxGainsStrategy
from app.services.tax.strategies.nps import NPSTaxGainsStrategy
from app.services.tax.strategies.epf import EPFTaxGainsStrategy

_tax_resolver = TaxRuleResolver(Path("app/config/tax_rates"))

# Register config-driven FIFO strategy for all lot-tracked capital gains types
_fifo_strategy = FifoTaxGainsStrategy(_tax_resolver)
for _key in [("STOCK_IN", "*"), ("STOCK_US", "*"), ("MF", "*"), ("GOLD", "*")]:
    register_tax_strategy_instance(_key, _fifo_strategy)

# SGB secondary sales + RSU post-vest gains use dedicated strategies
# (RBI-maturity exemption, RSU perquisite). Both resolve rates from YAML.
register_tax_strategy_instance(("SGB", "*"), SGBTaxGainsStrategy(_tax_resolver))
register_tax_strategy_instance(("RSU", "*"), RSUTaxGainsStrategy(_tax_resolver))

# NPS (Tier I 60%-exempt / Tier II slab) and EPF excess-interest (Rule 9D)
register_tax_strategy_instance(("NPS", "*"), NPSTaxGainsStrategy())
register_tax_strategy_instance(("EPF", "*"), EPFTaxGainsStrategy())

# Non-FIFO strategies
register_tax_strategy_instance(("REAL_ESTATE", "*"), RealEstateTaxGainsStrategy(_tax_resolver))
register_tax_strategy_instance(("FD", "*"), AccruedInterestTaxGainsStrategy())
register_tax_strategy_instance(("RD", "*"), AccruedInterestTaxGainsStrategy())


from app.services.member_service import MemberService


def get_member_service(db: Session = Depends(get_db)) -> MemberService:
    return MemberService(uow_factory=lambda: UnitOfWork(db))


def get_asset_service(db: Session = Depends(get_db)) -> AssetService:
    return AssetService(uow_factory=lambda: UnitOfWork(db))


def get_transaction_service(db: Session = Depends(get_db)) -> TransactionService:
    return TransactionService(uow_factory=lambda: UnitOfWork(db))


def get_strategy_returns_service(db: Session = Depends(get_db)) -> StrategyReturnsService:
    return StrategyReturnsService(
        uow_factory=lambda: UnitOfWork(db),
        strategy_registry=DefaultReturnsStrategyRegistry(),
    )


def get_portfolio_returns_service(db: Session = Depends(get_db)) -> PortfolioReturnsService:
    return PortfolioReturnsService(db, DefaultReturnsStrategyRegistry(), lambda: PortfolioReader(db))


def get_goal_service(db: Session = Depends(get_db)) -> GoalService:
    returns_svc = PortfolioReturnsService(db, DefaultReturnsStrategyRegistry(), lambda: PortfolioReader(db))
    return GoalService(uow_factory=lambda: UnitOfWork(db), returns_service=returns_svc,
                       read_factory=lambda: PortfolioReader(db))


def get_valuation_service(db: Session = Depends(get_db)) -> ValuationService:
    return ValuationService(uow_factory=lambda: UnitOfWork(db))


def get_fd_detail_service(db: Session = Depends(get_db)) -> FDDetailService:
    return FDDetailService(uow_factory=lambda: UnitOfWork(db))


def get_interest_rate_service(db: Session = Depends(get_db)) -> InterestRateService:
    return InterestRateService(uow_factory=lambda: UnitOfWork(db))


def get_important_data_service(db: Session = Depends(get_db)) -> ImportantDataService:
    return ImportantDataService(uow_factory=lambda: UnitOfWork(db))


def get_price_service(db: Session = Depends(get_db)) -> PriceService:
    return PriceService(db)


def get_snapshot_service(db: Session = Depends(get_db)) -> SnapshotService:
    return SnapshotService(db, lambda: PortfolioReader(db))


def get_tax_service(db: Session = Depends(get_db)) -> TaxService:
    return TaxService(
        uow_factory=lambda: UnitOfWork(db),
        resolver=_tax_resolver,
        read_factory=lambda: PortfolioReader(db),
    )


def get_corp_actions_service(db: Session = Depends(get_db)) -> CorpActionsService:
    return CorpActionsService(db)


def _itr_archive() -> ItrArchive:
    """Where generated and filed JSONs are also kept as files; off unless configured."""
    return ItrArchive(os.getenv("ITR_ARCHIVE_DIR") or None)


def get_itr_service(db: Session = Depends(get_db)) -> ItrService:
    return ItrService(
        uow_factory=lambda: UnitOfWork(db),
        tax_service=TaxService(uow_factory=lambda: UnitOfWork(db), resolver=_tax_resolver),
        market_data=ForeignMarketData(),
        archive=_itr_archive(),
    )


def get_itr_json_service(
    db: Session = Depends(get_db), svc: ItrService = Depends(get_itr_service)
) -> "ItrJsonService":
    from app.services.itr_json_service import ItrJsonService

    return ItrJsonService(uow_factory=lambda: UnitOfWork(db), itr_service=svc, archive=_itr_archive())
