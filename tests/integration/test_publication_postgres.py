"""Opt-in checks for a disposable local PostgreSQL database only."""

import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import sessionmaker

from app.modules.audit.persistence import AuditEvent
from app.modules.organization.application.set_requisition_publication import (
    SetRequisitionPublicationHandler,
)
from app.modules.organization.infrastructure.sqlalchemy_repository import (
    SqlAlchemyOrganizationRepository,
    SqlAlchemyUnitOfWork,
)
from app.shared.tenant_context import bind_tenant, install_tenant_context
from tests.postgres import isolated_schema


@pytest.fixture
def publication_database():
    with isolated_schema(os.environ["PUBLICATION_TEST_DATABASE_URL"]) as pair:
        yield pair


@pytest.mark.skipif(
    not os.environ.get("PUBLICATION_TEST_DATABASE_URL"),
    reason="Requires a disposable publication test database",
)
def test_postgres_migration_and_concurrent_publication(monkeypatch, publication_database):
    setup, runtime = publication_database
    sessions = sessionmaker(runtime)
    install_tenant_context(sessions)
    monkeypatch.setenv("MIGRATION_DATABASE_URL", setup.url.render_as_string(hide_password=False))
    config = Config()
    config.set_main_option("script_location", "migrations")
    command.upgrade(config, "d59a001")
    engine = setup
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenants (id, name, slug, created_at) VALUES ('publication-tenant', 'Demo', 'publication-demo', CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO users (id, created_at) VALUES ('publication-admin', CURRENT_TIMESTAMP)"
            )
        )
        connection.execute(
            text(
                "INSERT INTO requisitions (id, tenant_id, title, department, created_by, created_at) VALUES ('publication-job', 'publication-tenant', 'Engineer', 'Engineering', 'publication-admin', CURRENT_TIMESTAMP)"
            )
        )
    command.upgrade(config, "d216a001")
    with engine.connect() as connection:
        assert connection.execute(
            text("SELECT published, published_at FROM requisitions WHERE id='publication-job'")
        ).one() == (False, None)
        definition = connection.scalar(
            text("SELECT indexdef FROM pg_indexes WHERE indexname='ix_requisitions_public'")
        )
        assert "published_at DESC" in definition and "WHERE published" in definition

    barrier = Barrier(2)

    def publish():
        with sessions() as session:
            bind_tenant(session, "publication-tenant")
            handler = SetRequisitionPublicationHandler(
                SqlAlchemyOrganizationRepository(session), SqlAlchemyUnitOfWork(session)
            )
            barrier.wait(timeout=10)
            return handler.handle(
                tenant_id="publication-tenant",
                requisition_id="publication-job",
                published=True,
                actor_id="publication-admin",
                correlation_id="concurrent",
            )

    with ThreadPoolExecutor(max_workers=2) as executor:
        first, second = executor.map(lambda _: publish(), range(2))
    assert first.published and first.published_at == second.published_at
    with sessions() as session:
        bind_tenant(session, "publication-tenant")
        assert (
            len(
                session.scalars(
                    select(AuditEvent).where(AuditEvent.action == "requisition.published")
                ).all()
            )
            == 1
        )
    command.downgrade(config, "d59a001")
    assert inspect(engine).has_table("idempotency_records")
    assert "published" not in {
        column["name"] for column in inspect(engine).get_columns("requisitions")
    }
    with engine.connect() as connection:
        assert (
            connection.scalar(text("SELECT title FROM requisitions WHERE id='publication-job'"))
            == "Engineer"
        )
    command.upgrade(config, "d216a001")
