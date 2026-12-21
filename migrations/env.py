"""Alembic migration environment."""

from __future__ import annotations

from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, event, pool

import app.bank.models  # noqa: F401
import app.bills.models  # noqa: F401
import app.capture.models  # noqa: F401
import app.core.audit  # noqa: F401
import app.ocr.models  # noqa: F401
import app.payments.models  # noqa: F401
import app.people.models  # noqa: F401
import app.suppliers.models  # noqa: F401
from app.core.config import get_settings
from app.core.db import Base, _configure_sqlite_connection

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _get_url() -> str:
    configured = config.get_main_option("sqlalchemy.url")
    if configured and configured != "sqlite:///data/pharmabill.db":
        return configured
    settings = get_settings()
    settings.ensure_directories()
    return settings.sqlite_url


def run_migrations_offline() -> None:
    url = _get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    section = config.get_section(config.config_ini_section, {})
    section["sqlalchemy.url"] = _get_url()

    connectable = engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    event.listen(connectable, "connect", _configure_sqlite_connection)

    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
