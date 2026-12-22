import asyncio
import logging
import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError

from app.database import SessionLocal
from app.middleware.error_handler import AppError, app_error_handler, validation_error_handler
from app.services.deposits_service import DepositsService
from app.services.epf_auto_contrib_service import EPFAutoContribService
from app.api.dependencies import build_scheduler
from scripts.seed_interest_rates import seed

# Import all importer classes to trigger @register_importer decorators
# This must happen before any ImporterRegistry() is instantiated
import app.importers  # noqa: F401

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

logger = logging.getLogger(__name__)


class _SuppressLLMProbeFilter(logging.Filter):
    """Drop uvicorn access-log noise from local AI tools probing /v1/models.

    Some editor/assistant extensions probe localhost:8000 for an OpenAI-compatible
    endpoint. This repo has no /v1/* routes, so just silence the 404 access log
    instead of adding a fake endpoint.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        return "/v1/models" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_SuppressLLMProbeFilter())


def _tick() -> None:
    db = SessionLocal()
    try:
        ran = build_scheduler(db).tick()
        if ran:
            logger.info("Scheduled: ran %s", ", ".join(ran))
    finally:
        db.close()


async def _hourly_schedule():
    """Prices + snapshot daily, the statement check monthly from the 20th. What is due comes from stored runs,
    so a sleeping Mac only delays them. A failure is logged, kept for the Imports page and tried an hour later."""
    while True:
        try:
            await asyncio.to_thread(_tick)
        except Exception as e:
            logger.warning("Scheduled tick failed: %s", e)
        await asyncio.sleep(3600)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Seed interest rates (idempotent)
    try:
        db = SessionLocal()
        try:
            seed(db)
        finally:
            db.close()
    except Exception as e:
        logger.warning("Interest rate seed failed: %s", e)

    # Auto-mature FDs/RDs whose maturity date has passed
    try:
        db = SessionLocal()
        try:
            matured = DepositsService(db).mark_matured_fds()
            if matured:
                logger.info("Startup: marked %d FD(s)/RD(s) as matured", matured)
        finally:
            db.close()
    except Exception as e:
        logger.warning("Startup FD maturity check failed: %s", e)

    # Auto-fill missing EPF monthly contributions using the last known amounts.
    # Disabled by default; enable explicitly via EPF_AUTOFILL_ON_STARTUP=1.
    if os.getenv("EPF_AUTOFILL_ON_STARTUP", "0") == "1":
        try:
            db = SessionLocal()
            try:
                result = EPFAutoContribService(db).backfill_missing_contributions()
                if result["months_inserted"]:
                    logger.info(
                        "Startup: EPF auto-contrib filled %d month(s) across %d asset(s)",
                        result["months_inserted"],
                        result["assets_updated"],
                    )
            finally:
                db.close()
        except Exception as e:
            logger.warning("Startup EPF auto-contrib failed: %s", e)

    # The schedule runs only where it is enabled (the login agent), never in tests or a development server
    task = asyncio.create_task(_hourly_schedule()) if os.getenv("INBOX_SYNC_ENABLED", "0") == "1" else None
    yield
    if task is not None:
        task.cancel()


app = FastAPI(
    title="Financial Portfolio Tracker",
    version="0.1.0",
    description="Personal, local-first, single-user investment portfolio tracker",
    lifespan=lifespan,
)

# CORS — explicit origins from env; wildcard disables credentials
_cors_origins = [o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:3000").split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=_cors_origins != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Exception handlers
app.add_exception_handler(AppError, app_error_handler)
app.add_exception_handler(RequestValidationError, validation_error_handler)


@app.get("/health", tags=["health"])
async def health():
    return {"status": "ok"}


from app.api.members import router as members_router
from app.api.assets import router as assets_router
from app.api.transactions import router as transactions_router
from app.api.fd_detail import router as fd_detail_router
from app.api.valuations import router as valuations_router
from app.api.goals import router as goals_router
from app.api.important_data import router as important_data_router
from app.api.interest_rates import router as interest_rates_router
from app.api.returns import router as returns_router
from app.api.prices import router as prices_router
from app.api.imports import router as imports_router
from app.api.tax import router as tax_router
from app.api.snapshots import router as snapshots_router
from app.api.corp_actions import router as corp_actions_router
from app.api.itr import router as itr_router
from app.api.inbox import router as inbox_router
from app.api.entry_rules import router as entry_rules_router
from app.api.auth import verify_token

_auth = [Depends(verify_token)]

app.include_router(members_router, prefix="/api", dependencies=_auth)
app.include_router(assets_router, prefix="/api", dependencies=_auth)
app.include_router(transactions_router, prefix="/api", dependencies=_auth)
app.include_router(fd_detail_router, prefix="/api", dependencies=_auth)
app.include_router(valuations_router, prefix="/api", dependencies=_auth)
app.include_router(goals_router, prefix="/api", dependencies=_auth)
app.include_router(important_data_router, prefix="/api", dependencies=_auth)
app.include_router(interest_rates_router, prefix="/api", dependencies=_auth)
app.include_router(returns_router, prefix="/api", dependencies=_auth)
app.include_router(prices_router, prefix="/api", dependencies=_auth)
app.include_router(imports_router, prefix="/api", dependencies=_auth)
app.include_router(tax_router, prefix="/api", dependencies=_auth)
app.include_router(snapshots_router, prefix="/api", dependencies=_auth)
app.include_router(corp_actions_router, prefix="/api", dependencies=_auth)
app.include_router(itr_router, prefix="/api", dependencies=_auth)
app.include_router(inbox_router, prefix="/api", dependencies=_auth)
app.include_router(entry_rules_router, prefix="/api", dependencies=_auth)

# Serve frontend static files — must be mounted last so API routes take priority.
# Only active when the built frontend_static/ directory exists (i.e. inside Docker).
from pathlib import Path
from fastapi.staticfiles import StaticFiles

_frontend_static = Path(__file__).parent.parent / "frontend_static"
if _frontend_static.exists():
    app.mount("/", StaticFiles(directory=str(_frontend_static), html=True), name="frontend")
