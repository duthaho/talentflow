"""Explicit synthetic graph for every tenant table; missing builders fail closed."""

from datetime import UTC, datetime, timedelta
from hashlib import sha256
from uuid import uuid4

from app.modules.audit.infrastructure.chain import append_audit
from app.shared.models import Base


def seed_tenant(session, tenant):
    now = datetime.now(UTC)
    ids = {name: str(uuid4()) for name in Base.metadata.tables}
    ids["tenants"] = tenant
    user = ids["users"]
    interviewer = ids["calendar_interviewer"] = str(uuid4())
    case = ids["candidate_cases"]
    event = ids["webhook_events"]
    endpoint = ids["webhook_endpoints"]
    common = dict(tenant_id=tenant)
    rows = {
        "tenants": dict(id=tenant, name="Synthetic tenant", slug=tenant),
        "users": dict(id=user, email=f"{user}@example.test"),
        "memberships": dict(user_id=user, role="tenant_admin"),
        "requisitions": dict(
            title="Engineer",
            department="Engineering",
            created_by=user,
            published=True,
            published_at=now,
        ),
        "candidate_cases": dict(
            requisition_id=ids["requisitions"],
            first_name_enc=b"v1:synthetic-first",
            last_name_enc=b"v1:synthetic-last",
            email_enc=b"v1:synthetic-email",
            email_bidx=sha256(f"{tenant}:email".encode()).digest(),
            name_tokens_bidx=[sha256(f"{tenant}:name".encode()).digest()],
            source="staff",
            created_by=user,
        ),
        "interviews": dict(
            candidate_case_id=case, interviewer_id=interviewer, scheduled_at=now, created_by=user
        ),
        "interview_feedback": dict(
            interview_id=ids["interviews"],
            interviewer_id=interviewer,
            score=4,
            recommendation="hire",
            comments="Synthetic",
        ),
        "offers": dict(
            candidate_case_id=case,
            title="Engineer",
            annual_salary=100000,
            currency="USD",
            created_by=user,
        ),
        "approval_decisions": dict(
            offer_id=ids["offers"], step=1, actor_id=user, decision="approved"
        ),
        "calendar_subscriptions": dict(
            interviewer_id=interviewer,
            token_hash=sha256(tenant.encode()).hexdigest(),
            created_by=user,
            expires_at=now + timedelta(days=1),
        ),
        "candidate_attachments": dict(
            candidate_case_id=case,
            document_type="resume",
            original_filename="test.pdf",
            content_type="application/pdf",
            size_bytes=10,
            sha256="0" * 64,
            storage_key=uuid4().hex,
            created_by=user,
        ),
        "candidate_data_keys": dict(
            candidate_case_id=case, wrapped_dek="vault:v1:c3ludGhldGlj", kek_version=1
        ),
        "candidate_consents": dict(
            candidate_case_id=case, version="v1", text_enc=b"v1:synthetic-consent", accepted_at=now
        ),
        "candidate_legal_holds": dict(candidate_case_id=case, reason="Synthetic", created_by=user),
        "retention_policies": dict(retention_days=365),
        "idempotency_records": dict(
            actor_id=user,
            key="synthetic",
            fingerprint="0" * 64,
            state="completed",
            expires_at=now + timedelta(days=1),
        ),
        "inbox_messages": dict(consumer="test", event_id=str(uuid4()), event_type="test.v1"),
        "outbox_events": dict(topic="test.v1", payload_json={}),
        "notification_deliveries": dict(
            outbox_event_id=ids["outbox_events"], recipient_id=user, payload_json={}
        ),
        "onboarding_sagas": dict(
            candidate_case_id=case,
            start_date=now.date(),
            source_event_id=str(uuid4()),
            started_at=now,
        ),
        "onboarding_saga_steps": dict(
            saga_id=ids["onboarding_sagas"], attempt=1, step="notify", position=1
        ),
        "onboarding_tasks": dict(
            saga_id=ids["onboarding_sagas"],
            attempt=1,
            key="test",
            due_date=now.date(),
            created_at=now,
        ),
        "onboarding_erasure_tombstones": dict(
            candidate_case_id=str(uuid4()), erased_at=now, source_event_id=str(uuid4())
        ),
        "webhook_endpoints": dict(
            url="https://example.test/hook",
            status="enabled",
            created_by=user,
            created_at=now,
            updated_at=now,
        ),
        "webhook_events": dict(
            event_id=event, event_type="test.v1", body={}, occurred_at=now, received_at=now
        ),
        "webhook_subscriptions": dict(endpoint_id=endpoint, event_type="test.v1", created_at=now),
        "webhook_secrets": dict(
            endpoint_id=endpoint,
            status="current",
            ciphertext="synthetic",
            key_id="test",
            created_at=now,
        ),
        "webhook_deliveries": dict(
            endpoint_id=endpoint,
            event_id=event,
            event_type="test.v1",
            status="pending",
            kind="fanout",
            created_at=now,
        ),
        "webhook_delivery_attempts": dict(
            delivery_id=ids["webhook_deliveries"],
            attempt_number=1,
            started_at=now,
            duration_ms=1,
            signed_secret_ids="test",
        ),
        "webhook_delivery_pauses": dict(paused_since=now, reason="flag_off"),
    }
    assert set(rows) | {"audit_events", "audit_chain_heads"} == set(Base.metadata.tables)
    for table in Base.metadata.sorted_tables:
        if table.name in {"audit_events", "audit_chain_heads"}:
            continue
        values = dict(rows[table.name])
        if "tenant_id" in table.c:
            values.update(common)
        if "id" in table.c:
            values.setdefault("id", ids[table.name])
        session.execute(table.insert().values(**values))
        # Keep the administrator for JWT/RBAC tests; feed capabilities belong to
        # a distinct current interviewer, just as they do in the application.
        if table.name == "users":
            session.execute(
                table.insert().values(id=interviewer, email=f"{interviewer}@example.test")
            )
        elif table.name == "memberships":
            session.execute(
                table.insert().values(
                    id=str(uuid4()), tenant_id=tenant, user_id=interviewer, role="interviewer"
                )
            )
    append_audit(
        session,
        tenant_id=tenant,
        actor_id=user,
        action="test.seed",
        aggregate_type="candidate_case",
        aggregate_id=case,
        correlation_id=tenant,
    )
    session.flush()
    return ids
