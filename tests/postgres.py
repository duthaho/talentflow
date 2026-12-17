"""Disposable schema helpers: never impersonate a role with SET ROLE."""

import os
from contextlib import contextmanager
from uuid import uuid4

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url


@contextmanager
def isolated_schema(runtime_url):
    schema = "test_" + uuid4().hex
    admin = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    setup = create_engine(
        make_url(os.environ["MIGRATION_DATABASE_URL"]).update_query_dict(
            {"options": f"-csearch_path={schema}"}
        )
    )
    runtime = create_engine(
        make_url(runtime_url).update_query_dict({"options": f"-csearch_path={schema}"})
    )
    try:
        yield setup, runtime
    finally:
        runtime.dispose()
        setup.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def migrate_schema(engine, revision="head"):
    """Exercise the real migration chain with the schema owner's credentials."""
    import pytest
    from alembic import command
    from alembic.config import Config

    config = Config()
    config.set_main_option("script_location", "migrations")
    with pytest.MonkeyPatch.context() as environment:
        environment.setenv(
            "MIGRATION_DATABASE_URL", engine.url.render_as_string(hide_password=False)
        )
        command.upgrade(config, revision)
