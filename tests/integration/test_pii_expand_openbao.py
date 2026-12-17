"""Expand acceptance against migrated Postgres roles and real OpenBao AppRoles."""

import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.modules.attachments.infrastructure.filesystem_storage import LocalAttachmentStorage
from app.modules.candidates.infrastructure.pii_backfill import (
    CandidateCase,
    CandidateConsent,
    backfill_batch,
    incomplete_cases,
)
from app.modules.candidates.persistence import CandidateDataKey
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.organization.persistence import Membership, Requisition, Tenant, User
from app.modules.retention.infrastructure.sqlalchemy_repository import SqlAlchemyRetentionRepository
from app.modules.retention.persistence import RetentionPolicy
from app.shared.crypto.envelope import associated_data, open_value
from app.shared.crypto.ports import PiiIntegrityError
from app.shared.idempotency import IdempotencyRecord
from app.shared.tenant_context import bind_tenant, install_tenant_context
from tests.integration.test_pii_openbao import bao as openbao_fixture
from tests.postgres import isolated_schema, migrate_schema

bao = openbao_fixture

pytestmark = pytest.mark.pii_openbao
PII_SCHEMA_REVISION = "d214a001"


@pytest.fixture
def graph(bao, request):
    if not os.environ.get("MIGRATION_DATABASE_URL", "").startswith("postgresql"):
        pytest.fail("pii_openbao requires disposable PostgreSQL role URLs")
    _, clients, _ = bao
    with isolated_schema(os.environ["DATABASE_URL"]) as (setup, runtime):
        # Historical rollout proofs start before the irreversible M2 boundary;
        # current read/purge acceptance modules exercise head by default.
        migrate_schema(setup, getattr(request.module, "PII_SCHEMA_REVISION", "head"))
        tenants = [str(uuid4()), str(uuid4())]
        user, job = str(uuid4()), str(uuid4())
        with Session(setup) as session, session.begin():
            session.add(User(id=user, email="staff@example.test"))
            session.add_all(Tenant(id=t, name="Synthetic", slug=t) for t in tenants)
            session.flush()
            for tenant in tenants:
                session.add(Membership(tenant_id=tenant, user_id=user, role="tenant_admin"))
                session.add(
                    Requisition(
                        id=job if tenant == tenants[0] else str(uuid4()),
                        tenant_id=tenant,
                        title="Test",
                        department="Test",
                        created_by=user,
                    )
                )
                session.add(RetentionPolicy(tenant_id=tenant, retention_days=1))
        for tenant in tenants:
            clients["tf-key-provision"].provision_tenant_keys(tenant)
        sessions = sessionmaker(runtime, expire_on_commit=False, autoflush=False)
        install_tenant_context(sessions)
        yield setup, sessions, tenants, user, job


def legacy(session, tenant, user, job, *, purged=False):
    record = CandidateCase(
        id=str(uuid4()),
        tenant_id=tenant,
        requisition_id=job,
        first_name="Synthetic",
        last_name="Candidate",
        email=f"{uuid4()}@example.test",
        created_by=user,
        stage="rejected",
        terminal_at=datetime.now(UTC) - timedelta(days=2),
        anonymized_at=datetime.now(UTC) if purged else None,
    )
    session.add(record)
    session.flush()
    session.add(
        CandidateConsent(
            candidate_case_id=record.id,
            tenant_id=tenant,
            version="v1",
            text=None if purged else "Synthetic consent",
            accepted_at=datetime.now(UTC),
        )
    )
    session.add(
        IdempotencyRecord(
            id=str(uuid4()),
            tenant_id=tenant,
            actor_id=user,
            key=str(uuid4()),
            fingerprint="0" * 64,
            state="completed",
            expires_at=datetime.now(UTC) + timedelta(days=1),
            body={"id": record.id, "first_name": record.first_name, "email": record.email},
            status_code=201,
            headers={},
        )
    )
    return record.id


def test_backfill_resume_verify_and_roundtrip(graph, bao, monkeypatch):
    setup, _, tenants, user, job = graph
    api = bao[1]["tf-api"]
    with Session(setup) as s, s.begin():
        ids = [legacy(s, tenants[0], user, job) for _ in range(3)]
        purged = legacy(s, tenants[0], user, job, purged=True)
    with Session(setup) as s, s.begin():
        assert backfill_batch(s, api, batch_size=1) == 1
    # A failed/interrupted batch rolls back keys as well as ciphertext.
    with Session(setup) as s:
        assert backfill_batch(s, api, batch_size=1) == 1
        s.rollback()
    with Session(setup) as s:
        assert s.scalar(select(func.count()).select_from(CandidateDataKey)) == 1
        while backfill_batch(s, api, batch_size=1):
            s.commit()
        assert s.scalars(incomplete_cases()).all() == []
        assert backfill_batch(s, api) == 0
        assert s.scalar(select(func.count()).select_from(CandidateDataKey)) == 3
        old = s.get(CandidateCase, purged)
        assert old.first_name_enc is None and old.email_bidx is None
        assert s.get(CandidateDataKey, purged) is None
        for case_id in ids:
            row = s.get(CandidateCase, case_id)
            key = s.get(CandidateDataKey, case_id)
            assert key.kek_version == 1
            raw = api.unwrap_deks(tenants[0], [key.wrapped_dek])[0]
            for column in ("first_name", "last_name", "email"):
                ciphertext = getattr(row, column + "_enc")
                assert ciphertext.startswith(b"v1:")
                assert open_value(
                    ciphertext,
                    raw,
                    aad=associated_data(
                        table="candidate_cases",
                        column=column + "_enc",
                        tenant_id=tenants[0],
                        row_id=case_id,
                    ),
                ) == getattr(row, column)
            consent = s.get(CandidateConsent, case_id)
            assert (
                open_value(
                    consent.text_enc,
                    raw,
                    aad=associated_data(
                        table="candidate_consents",
                        column="text_enc",
                        tenant_id=tenants[0],
                        row_id=case_id,
                    ),
                )
                == consent.text
            )
            body = s.scalar(
                select(IdempotencyRecord).where(IdempotencyRecord.subject_id == case_id)
            )
            assert body.body_enc.startswith(b"v1:") and body.body is None
            assert CandidatePiiVault(s, api).open_body(body, case=row)["id"] == case_id
            assert len(row.email_bidx) == 32 and len(row.name_tokens_bidx) == 2
    # Verify mode needs no OpenBao access and reports the actual DB state.
    from app.workers.pii_backfill import main

    monkeypatch.setenv("WORKER_DATABASE_URL", setup.url.render_as_string(hide_password=False))
    assert main(["--verify"]) == 0


def test_expand_up_down_preserves_old_app_and_rls(graph, monkeypatch):
    setup, sessions, tenants, user, job = graph
    monkeypatch.setenv("MIGRATION_DATABASE_URL", setup.url.render_as_string(hide_password=False))
    config = Config()
    config.set_main_option("script_location", "migrations")
    command.downgrade(config, "d211a002")
    with setup.begin() as c:
        case_id = str(uuid4())
        c.execute(
            text("""INSERT INTO candidate_cases(id,tenant_id,requisition_id,first_name,last_name,email,stage,version,created_by,created_at)
            VALUES (:id,:t,:j,'Legacy','Candidate',:email,'applied',1,:u,now())"""),
            dict(id=case_id, t=tenants[0], j=job, u=user, email=f"{uuid4()}@example.test"),
        )
    command.upgrade(config, "d214a001")
    with setup.connect() as c:
        assert c.execute(
            text(
                "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='candidate_data_keys'::regclass"
            )
        ).one() == (True, True)
        assert (
            c.scalar(text("SELECT first_name FROM candidate_cases WHERE id=:id"), {"id": case_id})
            == "Legacy"
        )
        # An old app can still insert using only old columns after expand.
        c.execute(
            text("""INSERT INTO candidate_cases(id,tenant_id,requisition_id,first_name,last_name,email,stage,version,created_by,created_at)
            VALUES (:id,:t,:j,'Old','Writer',:email,'applied',1,:u,now())"""),
            dict(id=str(uuid4()), t=tenants[0], j=job, u=user, email=f"{uuid4()}@example.test"),
        )
        c.commit()
        assert "gin" in c.scalar(
            text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname='ix_candidate_cases_name_tokens_bidx'"
            )
        )
    with sessions() as s:
        bind_tenant(s, tenants[0])
        assert s.scalar(select(func.count()).select_from(CandidateCase)) == 2
    command.downgrade(config, "d211a002")
    assert "candidate_data_keys" not in inspect(setup).get_table_names()
    with setup.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM candidate_cases")) == 2
    command.upgrade(config, "d214a001")


def test_cross_tenant_lookup_and_guard_make_no_b_key_call(graph, bao):
    setup, sessions, tenants, user, job = graph
    api, compose = bao[1]["tf-api"], bao[2]
    with Session(setup) as s, s.begin():
        bjob = s.scalar(select(Requisition.id).where(Requisition.tenant_id == tenants[1]))
        bid = legacy(s, tenants[1], user, bjob)
        backfill_batch(s, api)
    before = compose("exec", "-T", "openbao", "cat", "/openbao/logs/audit.log")
    with sessions() as s:
        bind_tenant(s, tenants[0])
        vault = CandidatePiiVault(s, api)
        assert vault.lock_case(tenants[1], bid) is None
        assert (
            vault.seal_body(tenant_id=tenants[1], candidate_id=bid, record_id=str(uuid4()), body={})
            is None
        )
        assert s.scalars(select(CandidateDataKey)).all() == []
    # A bypass-loaded wrong row also fails before any transit call.
    with Session(setup) as s:
        row = s.get(CandidateCase, bid)
        bind_tenant(s, tenants[0])
        with pytest.raises(PiiIntegrityError):
            CandidatePiiVault(s, api).backfill(row)
    after = compose("exec", "-T", "openbao", "cat", "/openbao/logs/audit.log")
    assert tenants[1] not in after[len(before) :]
    # Use an existing case with the wrong tenant, so the failure proves the
    # composite ownership FK (rather than merely a missing-case FK).
    with Session(setup) as s, s.begin():
        aid = legacy(s, tenants[0], user, job)
    with Session(setup) as s:
        with pytest.raises(IntegrityError) as error:
            s.add(
                CandidateDataKey(
                    candidate_case_id=aid,
                    tenant_id=tenants[1],
                    wrapped_dek="vault:v1:YQ==",
                    kek_version=1,
                )
            )
            s.flush()
        assert error.value.orig.sqlstate == "23503"


@pytest.mark.parametrize("first", ["backfill", "purge"])
def test_purge_backfill_serializes_without_resurrection(graph, bao, tmp_path, first):
    setup, _, tenants, user, job = graph
    api = bao[1]["tf-api"]
    with Session(setup) as s, s.begin():
        case_id = legacy(s, tenants[0], user, job)
    storage = LocalAttachmentStorage(str(tmp_path))
    ready, release, second_started = Event(), Event(), Event()

    def purge(s):
        return SqlAlchemyRetentionRepository(s, attachment_storage=storage).purge_due(
            tenant_id=tenants[0], now=datetime.now(UTC)
        )

    def owner():
        with Session(setup) as s, s.begin():
            if first == "backfill":
                assert backfill_batch(s, api) == 1
            else:
                assert purge(s) == [case_id]
            ready.set()
            assert release.wait(20)

    def contender():
        assert ready.wait(20)
        with Session(setup) as s, s.begin():

            def started(conn, cursor, statement, params, context, many):
                if "FOR UPDATE" in statement:
                    second_started.set()

            event.listen(s.connection(), "before_cursor_execute", started)
            if first == "backfill":
                assert purge(s) == [case_id]
            else:
                assert backfill_batch(s, api) == 0  # Real SKIP LOCKED, no key minted.

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(owner), pool.submit(contender)
        try:
            assert second_started.wait(20)
            if first == "purge":
                b.result(timeout=20)
        finally:
            release.set()
        a.result(timeout=20)
        b.result(timeout=20)
    with Session(setup) as s, s.begin():
        assert backfill_batch(s, api) == 0
        row = s.get(CandidateCase, case_id)
        assert row.anonymized_at is not None
        assert row.first_name_enc is None and row.last_name_enc is None and row.email_enc is None
        assert row.email_bidx is None and row.name_tokens_bidx == []
        assert s.get(CandidateDataKey, case_id) is None
        assert s.get(CandidateConsent, case_id).text_enc is None
        assert s.scalar(select(IdempotencyRecord.body_enc)) is None


def test_staff_endpoint_real_postgres_and_openbao(graph, bao, monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.shared.settings import Settings

    setup, sessions, tenants, user, job = graph
    root, clients, _ = bao
    api = clients["tf-api"]
    monkeypatch.setenv("OPENBAO_ROLE_ID", api._role_id)
    monkeypatch.setenv("OPENBAO_SECRET_ID", api._secret_id)
    root.rotate_kek(tenants[0])
    app = create_app(
        sessions.kw["bind"].url.render_as_string(hide_password=False),
        Settings(
            app_env="test",
            rate_limit_enabled=False,
            key_service_backend="openbao",
            openbao_addr=os.environ["PII_OPENBAO_TEST_ADDR"],
        ),
    )
    headers = {"X-Tenant-Id": tenants[0], "X-Actor-Id": user, "Idempotency-Key": "real-create"}
    payload = dict(
        requisition_id=job, first_name="Real", last_name="Candidate", email="real@example.test"
    )
    with TestClient(app) as client:
        result = client.post("/v1/candidate-cases", headers=headers, json=payload)
        assert result.status_code == 201, result.text
        assert (
            client.post("/v1/candidate-cases", headers=headers, json=payload).json()
            == result.json()
        )
        with Session(setup) as s:
            row = s.get(CandidateCase, result.json()["id"])
            key = s.get(CandidateDataKey, row.id)
            assert key.kek_version == 2 and key.wrapped_dek.startswith("vault:v2:")
            assert row.email_enc.startswith(b"v1:") and row.name_tokens_bidx
            body = s.scalar(select(IdempotencyRecord))
            assert body.subject_id == row.id and body.body_enc.startswith(b"v1:")
