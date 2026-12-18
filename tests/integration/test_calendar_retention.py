from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.main import create_app
from app.modules.audit.infrastructure.chain import verify_tenant
from app.modules.calendar.infrastructure.maintenance import purge_calendar_subscriptions
from app.shared.models import AuditEvent, CalendarSubscription
from app.workers.retention import ScheduledRetentionCycle
from tests.integration.test_interviewer_feedback import setup_interview_context


def test_retention_cycle_purges_only_old_inactive_links_without_candidate_policy(tmp_path):
    with TestClient(create_app(f"sqlite:///{tmp_path}/calendar.db")) as client:
        _, headers, _ = setup_interview_context(client)
        ids = [
            client.post("/v1/calendar-subscriptions", headers=headers, json={}).json()["id"]
            for _ in range(5)
        ]
        now = datetime.now(UTC)
        with client.app.state.session_factory() as session:
            # Old expiry; old revocation with future expiry; recent expiry;
            # recent revocation; active. Only the first two may be purged.
            session.get(CalendarSubscription, ids[0]).expires_at = now - timedelta(days=31)
            session.get(CalendarSubscription, ids[1]).revoked_at = now - timedelta(days=31)
            session.get(CalendarSubscription, ids[2]).expires_at = now - timedelta(days=29)
            session.get(CalendarSubscription, ids[3]).revoked_at = now - timedelta(days=29)
            session.commit()
        cycle = ScheduledRetentionCycle(
            client.app.state.session_factory,
            schedule_seconds=60,
            batch_size=1,
            storage=str(tmp_path),
        )
        assert cycle() == 1  # Batch bound, independent of candidate retention policies.
        assert cycle() == 0  # Schedule bound.
        with client.app.state.session_factory() as session:
            assert purge_calendar_subscriptions(session, batch_size=1, retention_days=30) == 1
            assert purge_calendar_subscriptions(session, batch_size=1, retention_days=30) == 0
            assert set(session.scalars(select(CalendarSubscription.id))) == set(ids[2:])
            audits = session.scalars(
                select(AuditEvent).where(AuditEvent.action == "calendar_subscription.purged")
            ).all()
            assert {row.aggregate_id for row in audits} == set(ids[:2])
            assert all(
                row.actor_id == "system:retention" and row.metadata_json == {} for row in audits
            )
            assert verify_tenant(session, headers["X-Tenant-Id"]) is None


def test_purge_rolls_back_deletion_when_audit_fails(monkeypatch):
    with TestClient(create_app("sqlite://")) as client:
        _, headers, _ = setup_interview_context(client)
        ident = client.post("/v1/calendar-subscriptions", headers=headers, json={}).json()["id"]
        with client.app.state.session_factory() as session:
            session.get(CalendarSubscription, ident).expires_at = datetime.now(UTC) - timedelta(
                days=2
            )
            session.commit()

        def fail(*args, **kwargs):
            raise RuntimeError("audit unavailable")

        monkeypatch.setattr("app.modules.calendar.infrastructure.maintenance.append_audit", fail)
        with client.app.state.session_factory() as session:
            with pytest.raises(RuntimeError, match="audit unavailable"):
                purge_calendar_subscriptions(session, batch_size=10, retention_days=1)
            session.rollback()
            assert session.get(CalendarSubscription, ident) is not None
