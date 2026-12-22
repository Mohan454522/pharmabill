"""PharmaBill FastAPI application entry point."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.bank.routes import router as bank_router
from app.bills.medicines import fill_medicine_list, save_dataset
from app.bills.routes import router as bills_router
from app.capture.routes import router as documents_router
from app.core.backup import BackupScheduler
from app.core.config import get_lan_ip, get_settings
from app.core.db import configure_database, db_session
from app.core.errors import InputError
from app.ocr.worker import get_ocr_worker, reparse_stored_lines
from app.payments.routes import router as payments_router
from app.people.routes import router as people_router
from app.people.service import ensure_default_settings
from app.reports.routes import router as reports_router
from app.suppliers.routes import router as suppliers_router
from app.web.access import pin_middleware
from app.web.deps import STATIC_DIR
from app.web.home import router as home_router

logger = logging.getLogger("pharmabill")


def format_local_started_at() -> str:
    """Format current server startup timestamp in local time (e.g. 2026-12-02 11:15:00 IST)."""
    now = datetime.now().astimezone()
    offset = now.strftime("%z")
    if offset == "+0530":
        tz_label = "IST"
    elif len(offset) == 5:
        tz_label = f"UTC{offset[:3]}:{offset[3:]}"
    else:
        tz_label = now.tzname() or "local"
    return f"{now.strftime('%Y-%m-%d %H:%M:%S')} {tz_label}"


def run_migrations(db_path: Path | None = None) -> None:
    """Apply Alembic migrations to head."""
    settings = get_settings()
    target_db = db_path or settings.db_path
    alembic_ini = Path(__file__).resolve().parent.parent / "alembic.ini"
    cfg = AlembicConfig(str(alembic_ini))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{target_db.as_posix()}")
    command.upgrade(cfg, "head")


def _bad_input(_request: Request, exc: Exception) -> PlainTextResponse:
    """A bad date or amount in a link that no page handles itself: say what is wrong instead of a crash page."""
    return PlainTextResponse(str(exc), status_code=400)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    settings.ensure_directories()
    configure_database(settings.db_path)
    run_migrations(settings.db_path)
    with db_session() as db:
        ensure_default_settings(db)
        db.execute(text("PRAGMA optimize=0x10002"))  # table statistics: SQLite then picks the right index as data grows
    try:
        with db_session() as db:
            fill_medicine_list(db)
            db.commit()
            reparse_stored_lines(db)
        save_dataset()
    except Exception:  # never block start-up; lines can still be edited by hand
        logger.exception("Filling the medicine list or re-reading stored lines failed")
    _app.state.started_at = format_local_started_at()
    worker = get_ocr_worker()
    worker.start()
    backups = BackupScheduler()
    backups.start()  # first check right away: a copy is made if the last one is over a day old
    lan_ip = get_lan_ip()
    logger.info("PharmaBill started: http://%s:%s (local: http://localhost:%s)", lan_ip, settings.port, settings.port)
    try:
        yield
    finally:
        backups.stop()
        worker.stop()


def create_app(*, run_startup_migrations: bool = True) -> FastAPI:
    """Build and configure the FastAPI application."""
    settings = get_settings()
    app = FastAPI(
        title="PharmaBill",
        version=settings.app_version,
        lifespan=lifespan if run_startup_migrations else None,
    )
    app.state.started_at = format_local_started_at()
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    for router in (home_router, suppliers_router, payments_router, bank_router, reports_router,
                   documents_router, bills_router, people_router):
        app.include_router(router)
    app.middleware("http")(pin_middleware)
    app.add_middleware(GZipMiddleware, minimum_size=1000)  # long lists shrink about 20 times on shop Wi-Fi
    app.add_exception_handler(InputError, _bad_input)
    return app


app = create_app()
