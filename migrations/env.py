from __future__ import annotations

import os
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

import app.shared.models  # noqa: F401 - load every bounded-context mapping
from app.shared.database import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# MIGRATION_DATABASE_URL is the deployment source of truth. Keeping the URL out of
# alembic.ini prevents credentials from being committed.
config.set_main_option(
    "sqlalchemy.url",
    os.environ.get("MIGRATION_DATABASE_URL", "sqlite:///talentflow.db").replace("%", "%%"),
)
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
