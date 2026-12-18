"""Real PostgreSQL row locks and RLS roles; each test owns a disposable schema."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.modules.calendar.application.calendar_subscription import (
    CalendarScope,
    CalendarSubscriptionLimitError,
    CalendarSubscriptionService,
)
from app.modules.calendar.infrastructure.maintenance import purge_calendar_subscriptions
from app.modules.calendar.infrastructure.sqlalchemy_repository import SqlAlchemyCalendarRepository
from app.shared.models import AuditEvent, CalendarSubscription, Membership, Tenant, User
from app.shared.tenant_context import bind_tenant, install_tenant_context
from tests.postgres import isolated_schema, migrate_schema

pytestmark = pytest.mark.skipif(
    not os.getenv("DATABASE_URL", "").startswith("postgresql"),
    reason="requires disposable PostgreSQL and app/worker/migrator credentials",
)


@pytest.fixture
def calendar_db():
    with isolated_schema(os.environ["DATABASE_URL"]) as (setup, runtime):
        migrate_schema(setup)
        with Session(setup) as session:
            session.add(Tenant(id="calendar-tenant", name="Calendar", slug="calendar"))
            session.add(User(id="calendar-interviewer"))
            session.flush()
            session.add(
                Membership(
                    tenant_id="calendar-tenant", user_id="calendar-interviewer", role="interviewer"
                )
            )
            session.commit()
        sessions = sessionmaker(runtime, autoflush=False, expire_on_commit=False)
        install_tenant_context(sessions)
        yield setup, sessions


def _create(repository, limit):
    return CalendarSubscriptionService(repository, lifetime_days=90, max_active_links=limit).create(
        tenant_id="calendar-tenant",
        interviewer_id=None,
        actor_id="calendar-interviewer",
        scope=CalendarScope.SELF,
    )


@pytest.mark.parametrize("initial", [0, 1])
def test_parallel_creators_cannot_exceed_last_available_slot(calendar_db, initial):
    _, sessions = calendar_db
    with sessions() as session:
        bind_tenant(session, "calendar-tenant")
        for _ in range(initial):
            _create(SqlAlchemyCalendarRepository(session), initial + 1)

    start = Barrier(2)

    class ConcurrentRepository(SqlAlchemyCalendarRepository):
        def lock_interviewer(self, **kwargs):
            start.wait(timeout=10)
            return super().lock_interviewer(**kwargs)

    def create_one(_):
        with sessions() as session:
            bind_tenant(session, "calendar-tenant")
            try:
                _create(ConcurrentRepository(session), initial + 1)
                return "created"
            except CalendarSubscriptionLimitError:
                return "limit"

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert sorted(executor.map(create_one, range(2))) == ["created", "limit"]
    with sessions() as session:
        bind_tenant(session, "calendar-tenant")
        assert len(session.scalars(select(CalendarSubscription)).all()) == initial + 1
        assert (
            len(
                session.scalars(
                    select(AuditEvent).where(AuditEvent.action == "calendar_subscription.created")
                ).all()
            )
            == initial + 1
        )


def test_membership_feed_check_and_worker_purge_with_real_roles(calendar_db):
    setup, sessions = calendar_db
    with sessions() as session:
        bind_tenant(session, "calendar-tenant")
        subscription, _ = _create(SqlAlchemyCalendarRepository(session), 1)
        assert (
            SqlAlchemyCalendarRepository(session).get_active_by_token_hash(
                token_hash=subscription.token_hash, now=datetime.now(UTC)
            )
            is not None
        )
    with Session(setup) as session:
        session.delete(session.scalar(select(Membership)))
        session.commit()
    with sessions() as session:
        bind_tenant(session, "calendar-tenant")
        assert (
            SqlAlchemyCalendarRepository(session).get_active_by_token_hash(
                token_hash=subscription.token_hash, now=datetime.now(UTC)
            )
            is None
        )
    with Session(setup) as session:
        session.get(CalendarSubscription, subscription.id).expires_at = datetime.now(
            UTC
        ) - timedelta(days=31)
        session.commit()
    worker = create_engine(
        setup.url.set(
            username="talentflow_worker",
            password=make_url(os.environ["WORKER_DATABASE_URL"]).password,
        )
    )
    try:
        with Session(worker) as session:
            assert purge_calendar_subscriptions(session, batch_size=1, retention_days=30) == 1
            assert session.get(CalendarSubscription, subscription.id) is None
            assert (
                session.scalar(
                    select(AuditEvent).where(AuditEvent.action == "calendar_subscription.purged")
                )
                is not None
            )
    finally:
        worker.dispose()
