"""DUTH-211: real-role, migrated PostgreSQL behavioral proofs (AC1–AC7, B4–B7)."""

import os
from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session, sessionmaker

from app.main import create_app
from app.modules.audit.infrastructure.chain import append_audit, verify_tenant
from app.modules.audit.infrastructure.models import AuditChainHead
from app.modules.candidates.infrastructure.public_application import SqlAlchemyApplicationRepository
from app.modules.candidates.persistence import CandidateCase, CandidateConsent
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.organization.persistence import Requisition
from app.shared.models import Base
from app.shared.settings import Settings
from app.shared.tenant_context import bind_tenant, install_tenant_context
from tests.fixtures.rls import seed_tenant
from tests.integration.test_public_careers import apply
from tests.integration.test_tenant_rbac import bootstrap_tenant
from tests.postgres import isolated_schema, migrate_schema


def _apply_revision(engine, module, direction):
    """Isolate RLS/index reversibility from irreversible PII data erasure."""
    from importlib import import_module

    from alembic.migration import MigrationContext
    from alembic.operations import Operations

    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            # The later expand migration attached another policy to the same
            # function. Detach/restore that dependency within this isolated
            # policy test, without undoing the PII data migration.
            schema = connection.dialect.identifier_preparer.quote_schema(
                connection.scalar(text("SELECT current_schema()"))
            )
            if module == "d211a001_tenant_rls" and direction == "downgrade":
                connection.exec_driver_sql(
                    f"DROP POLICY tenant_isolation ON {schema}.candidate_data_keys"
                )
            getattr(import_module("migrations.versions." + module), direction)()
            if module == "d211a001_tenant_rls" and direction == "upgrade":
                connection.exec_driver_sql(f"""CREATE POLICY tenant_isolation ON {schema}.candidate_data_keys
                    FOR ALL TO talentflow_app
                    USING (tenant_id = {schema}.app_current_tenant())
                    WITH CHECK (tenant_id = {schema}.app_current_tenant())""")


TABLES = sorted(t.name for t in Base.metadata.tables.values() if "tenant_id" in t.c)


def test_verified_context_wins_and_repository_lookup_does_not_rebind(graph):
    _, _, sessions, _ = graph
    with sessions() as session:
        session.info["tenant_id"] = "rls-b"
        session.info["event_request"] = SimpleNamespace(state=SimpleNamespace(tenant_id="rls-a"))
        assert session.scalar(text("SELECT current_setting('app.tenant_id', true)")) == "rls-a"
        bind_tenant(session, "rls-a")
        with pytest.raises(ValueError, match="Cannot rebind a verified request"):
            bind_tenant(session, "rls-b")
        tenant = SqlAlchemyApplicationRepository(session).tenant("rls-b")
        assert tenant.id == "rls-b"
        assert tenant.retention_days is None  # The other tenant's policy stays hidden.
        assert session.info["tenant_id"] == "rls-a"
        assert session.scalar(text("SELECT current_setting('app.tenant_id', true)")) == "rls-a"
        session.commit()
        assert session.scalar(text("SELECT current_setting('app.tenant_id', true)")) == "rls-a"


def test_postgres_careers_consent_retention_and_application(graph, tmp_path):
    app = create_app(
        os.environ["DATABASE_URL"],
        Settings(app_env="test", rate_limit_enabled=False, attachment_storage_root=str(tmp_path)),
    )
    with TestClient(app) as client:
        admin = uuid4().hex
        tenant = bootstrap_tenant(client, uuid4().hex, admin)
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": admin}
        response = client.put("/v1/retention-policy", headers=headers, json={"retention_days": 365})
        assert response.status_code == 200, response.text
        job = client.post(
            "/v1/requisitions", headers=headers, json={"title": "Engineer", "department": "Demo"}
        ).json()
        response = client.patch(
            f"/v1/requisitions/{job['id']}/publication", headers=headers, json={"published": True}
        )
        assert response.status_code == 200, response.text
        response = client.get(f"/v1/public/tenants/{tenant['slug']}/consent")
        assert response.status_code == 200, response.text
        consent = response.json()["text"]
        assert "for 365 days" in consent
        response = apply((app, client, tenant, headers, job, tmp_path))
        assert response.status_code == 202, response.text
        with app.state.session_factory() as session:
            bind_tenant(session, tenant["id"])
            session.info["key_service"] = app.state.key_service
            row = session.scalar(select(CandidateCase))
            accepted = session.get(CandidateConsent, row.id)
            assert CandidatePiiVault(session).open_consent(row, accepted) == consent


@pytest.fixture(scope="module")
def graph():
    if not os.getenv("MIGRATION_DATABASE_URL", "").startswith("postgresql"):
        if os.getenv("CI"):
            pytest.fail("CI must supply real PostgreSQL role URLs for the required RLS suite")
        pytest.skip("requires disposable PostgreSQL with app, worker and migrator roles")
    with isolated_schema(os.environ["DATABASE_URL"]) as (setup, runtime):
        migrate_schema(setup)
        with Session(setup) as session, session.begin():
            ids = {tenant: seed_tenant(session, tenant) for tenant in ("rls-a", "rls-b")}
        sessions = sessionmaker(runtime, autoflush=False, expire_on_commit=False)
        install_tenant_context(sessions)
        yield setup, runtime, sessions, ids


@pytest.mark.parametrize("table", TABLES)
def test_predicate_free_isolation_missing_and_empty_context(graph, table):
    setup, _, sessions, _ = graph
    with setup.connect() as c:
        assert set(c.scalars(text(f"SELECT tenant_id FROM {table}"))) == {"rls-a", "rls-b"}
        flags = c.execute(
            text("""SELECT relrowsecurity, relforcerowsecurity FROM pg_class
            WHERE oid=to_regclass(:table)"""),
            {"table": table},
        ).one()
        assert flags == (True, True)
        assert (
            c.scalar(
                text("""SELECT count(*) FROM pg_policies WHERE schemaname=current_schema()
            AND tablename=:table AND policyname='tenant_isolation' AND cmd='ALL'
            AND roles=ARRAY['talentflow_app']::name[] AND qual=with_check"""),
                {"table": table},
            )
            == 1
        )
    for tenant in ("rls-a", "rls-b", None, ""):
        with sessions() as session:
            if tenant:
                bind_tenant(session, tenant)
            assert session.scalar(text("SELECT current_user")) == "talentflow_app"
            rows = session.scalars(text(f"SELECT tenant_id FROM {table}")).all()
            # The fixture has an admin and a separate calendar interviewer.
            expected_count = 2 if table == "memberships" else 1
            assert rows == [tenant] * expected_count if tenant else rows == []


def test_cross_tenant_writes_and_predicate_free_mutation(graph):
    _, _, sessions, ids = graph
    for statement in (
        "INSERT INTO retention_policies (tenant_id, retention_days, updated_at) VALUES ('rls-b', 1, now())",
        "UPDATE retention_policies SET tenant_id='rls-b' WHERE tenant_id='rls-a'",
    ):
        with sessions() as s:
            bind_tenant(s, "rls-a")
            with pytest.raises(DBAPIError) as error:
                s.execute(text(statement))
            assert error.value.orig.sqlstate == "42501"
    with sessions() as s:
        bind_tenant(s, "rls-a")
        assert s.execute(text("UPDATE retention_policies SET retention_days=366")).rowcount == 1
        assert s.execute(text("DELETE FROM retention_policies")).rowcount == 1
        s.rollback()
    with sessions() as s:
        bind_tenant(s, "rls-a")
        row = Requisition(
            tenant_id="rls-a",
            title="Own write",
            department="Test",
            created_by=ids["rls-a"]["users"],
        )
        s.add(row)
        s.flush()
        assert s.get(Requisition, row.id).title == "Own write"
        s.rollback()


def test_same_backend_after_commit_rollback_and_mid_request_commit(graph):
    _, runtime, _, _ = graph
    engine = create_engine(runtime.url, pool_size=1, max_overflow=0)
    sessions = sessionmaker(engine)
    install_tenant_context(sessions)
    try:
        pids = []
        for tenant in ("rls-a", None, "rls-b", None):
            with sessions() as s:
                if tenant:
                    bind_tenant(s, tenant)
                pids.append(s.scalar(text("SELECT pg_backend_pid()")))
                assert set(s.scalars(text("SELECT tenant_id FROM candidate_cases"))) == (
                    {tenant} if tenant else set()
                )
                s.commit() if tenant == "rls-a" else s.rollback()
        assert len(set(pids)) == 1
        with sessions() as s:
            bind_tenant(s, "rls-a")
            s.execute(text("SELECT 1"))
            s.commit()
            assert set(s.scalars(text("SELECT tenant_id FROM candidate_cases"))) == {"rls-a"}
    finally:
        engine.dispose()


def test_audit_head_lock_upsert_atomicity_and_worker_verifies_all(graph):
    _, runtime, sessions, _ = graph
    with sessions() as s:
        bind_tenant(s, "rls-a")
        for _ in range(2):
            append_audit(
                s,
                tenant_id="rls-a",
                actor_id="test",
                action="test.append",
                aggregate_type="test",
                aggregate_id="test",
                correlation_id="test",
            )
            s.flush()
        assert verify_tenant(s, "rls-a") is None
        assert (
            s.scalar(
                select(AuditChainHead).where(AuditChainHead.tenant_id == "rls-b").with_for_update()
            )
            is None
        )
        s.rollback()
        bind_tenant(s, "rls-a")
        assert s.scalar(select(AuditChainHead.seq)) == 1
    for tenant in ("rls-b", "rls-absent"):
        with sessions() as s:
            bind_tenant(s, "rls-a")
            with pytest.raises(DBAPIError) as error:
                s.execute(
                    insert(AuditChainHead)
                    .values(tenant_id=tenant, seq=1, hash="0" * 64)
                    .on_conflict_do_update(index_elements=["tenant_id"], set_=dict(seq=2))
                )
            assert error.value.orig.sqlstate == "42501"
    worker = create_engine(
        runtime.url.set(
            username="talentflow_worker",
            password=make_url(os.environ["WORKER_DATABASE_URL"]).password,
        )
    )
    try:
        with Session(worker) as s:
            assert s.scalar(text("SELECT current_user")) == "talentflow_worker"
            assert set(s.scalars(select(AuditChainHead.tenant_id))) == {"rls-a", "rls-b"}
            for tenant in ("rls-a", "rls-b"):
                assert verify_tenant(s, tenant) is None
    finally:
        worker.dispose()


def test_lookup_privileges_search_path_and_lifecycle(graph):
    setup, runtime, sessions, _ = graph
    with setup.connect() as c:
        schema = c.scalar(text("SELECT current_schema()"))
        function = f"{schema}.calendar_feed_tenant(text)"
        definition = c.execute(
            text("""SELECT prosecdef, proconfig, proacl::text, prosrc
            FROM pg_proc WHERE oid=to_regprocedure(:fn)"""),
            {"fn": function},
        ).one()
        assert definition.prosecdef
        assert definition.proconfig == ["search_path=pg_catalog, pg_temp"]
        assert not c.scalar(
            text(
                "SELECT EXISTS (SELECT FROM aclexplode((SELECT proacl FROM pg_proc WHERE oid=to_regprocedure(:fn))) WHERE grantee=0 AND privilege_type='EXECUTE')"
            ),
            {"fn": function},
        )
        assert f"{schema}.calendar_subscriptions" in definition.prosrc
        assert not c.scalar(
            text("SELECT has_function_privilege('talentflow_worker',:fn,'EXECUTE')"),
            {"fn": function},
        )
    with sessions() as s:
        for tenant in ("rls-a", "rls-b"):
            assert (
                s.scalar(
                    text(f"SELECT {schema}.calendar_feed_tenant(:hash)"),
                    {"hash": sha256(tenant.encode()).hexdigest()},
                )
                == tenant
            )
        assert (
            s.scalar(text(f"SELECT {schema}.calendar_feed_tenant(:hash)"), {"hash": "unknown"})
            is None
        )
    with setup.begin() as c:
        c.execute(
            text("UPDATE calendar_subscriptions SET revoked_at=now() WHERE tenant_id='rls-a'")
        )
        c.execute(
            text(
                "UPDATE calendar_subscriptions SET expires_at=now()-interval '1 day' WHERE tenant_id='rls-b'"
            )
        )
    try:
        with sessions() as s:
            for tenant in ("rls-a", "rls-b"):
                assert (
                    s.scalar(
                        text(f"SELECT {schema}.calendar_feed_tenant(:hash)"),
                        {"hash": sha256(tenant.encode()).hexdigest()},
                    )
                    is None
                )
    finally:
        with setup.begin() as c:
            c.execute(
                text(
                    "UPDATE calendar_subscriptions SET revoked_at=NULL, expires_at=now()+interval '1 day'"
                )
            )


def test_policy_migration_roundtrip_retains_data(graph, monkeypatch):
    setup, _, _, _ = graph
    _apply_revision(setup, "d211a001_tenant_rls", "downgrade")
    with setup.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM candidate_cases")) == 2
        assert not c.scalar(
            text("SELECT relrowsecurity FROM pg_class WHERE oid='candidate_cases'::regclass")
        )
        assert (
            c.scalar(text("SELECT to_regprocedure(current_schema()||'.app_current_tenant()')"))
            is None
        )
        assert (
            c.scalar(
                text("SELECT to_regprocedure(current_schema()||'.calendar_feed_tenant(text)')")
            )
            is None
        )
    _apply_revision(setup, "d211a001_tenant_rls", "upgrade")
    with setup.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM candidate_cases")) == 2


def test_real_api_context_membership_header_rejection_public_paths_and_write_error(monkeypatch):
    if not os.getenv("MIGRATION_DATABASE_URL", "").startswith("postgresql"):
        if os.getenv("CI"):
            pytest.fail("RLS API suite requires PostgreSQL")
        pytest.skip("requires disposable PostgreSQL")
    app = create_app(os.environ["DATABASE_URL"], Settings(app_env="test", rate_limit_enabled=False))
    engine = app.state.session_factory.kw["bind"]
    captured = []

    def capture(c, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("SELECT", "INSERT")) and any(
            name in statement for name in ("memberships", "requisitions")
        ):
            with c.connection.cursor() as probe:
                probe.execute("SELECT current_setting('app.tenant_id',true), current_user")
                captured.append((statement, *probe.fetchone()))

    event.listen(engine, "before_cursor_execute", capture)
    with TestClient(app, raise_server_exceptions=False) as client:
        admin = uuid4().hex
        response = client.post(
            "/v1/tenants", json={"name": "RLS API", "slug": uuid4().hex, "admin_id": admin}
        )
        assert response.status_code == 201, response.text
        tenant = response.json()
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": admin}
        captured.clear()
        assert client.get("/v1/requisitions", headers=headers).status_code == 200
        assert any("memberships" in q for q, _, _ in captured)
        assert any("requisitions" in q for q, _, _ in captured)
        assert all((t, role) == (tenant["id"], "talentflow_app") for _, t, role in captured)
        captured.clear()
        assert (
            client.get(
                "/v1/requisitions", headers={**headers, "X-Tenant-Id": "other-tenant"}
            ).status_code
            == 403
        )
        assert all("memberships" in q for q, _, _ in captured)
        assert client.get(f"/v1/public/tenants/{tenant['slug']}/requisitions").status_code == 200
        assert client.get("/v1/calendar-feeds/unknown.ics").status_code == 404

        from app.modules.organization.infrastructure.sqlalchemy_repository import (
            SqlAlchemyOrganizationRepository,
        )

        original_create = SqlAlchemyOrganizationRepository.create_requisition

        def wrong_tenant(self, **kwargs):
            original_create(self, **kwargs)
            self._session.execute(
                text(
                    "INSERT INTO retention_policies (tenant_id,retention_days,updated_at) VALUES ('private-other-tenant',1,now())"
                )
            )

        monkeypatch.setattr(SqlAlchemyOrganizationRepository, "create_requisition", wrong_tenant)
        response = client.post(
            "/v1/requisitions", headers=headers, json={"title": "Test", "department": "Test"}
        )
        assert response.status_code == 500, response.text
        assert response.headers["content-type"] == "application/problem+json"
        assert "private-other-tenant" not in response.text
        assert "INSERT" not in response.text and "42501" not in response.text
        assert client.get("/v1/requisitions", headers=headers).json()["total"] == 0
        with app.state.session_factory() as session:
            bind_tenant(session, tenant["id"])
            assert (
                session.scalar(
                    text("SELECT count(*) FROM audit_events WHERE action='requisition.created'")
                )
                == 0
            )


def test_postgres_feed_http_lifecycle_and_jwt_tenant_wins(graph, monkeypatch, request):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from app.modules.identity.application.authentication import AuthenticatedPrincipal
    from app.workers import audit_verify

    # Use public, as the deployed SECURITY DEFINER lookup is explicitly public.
    setup = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    tenant = str(uuid4())
    with Session(setup) as s, s.begin():
        ids = seed_tenant(s, tenant)

    def cleanup():
        try:
            with setup.begin() as connection:
                for table in reversed(Base.metadata.sorted_tables):
                    if "tenant_id" in table.c:
                        connection.execute(table.delete().where(table.c.tenant_id == tenant))
                connection.execute(
                    Base.metadata.tables["tenants"]
                    .delete()
                    .where(Base.metadata.tables["tenants"].c.id == tenant)
                )
                connection.execute(
                    Base.metadata.tables["users"]
                    .delete()
                    .where(
                        Base.metadata.tables["users"].c.id.in_(
                            [ids["users"], ids["calendar_interviewer"]]
                        )
                    )
                )
        finally:
            setup.dispose()

    request.addfinalizer(cleanup)
    app = create_app(os.environ["DATABASE_URL"], Settings(app_env="test", rate_limit_enabled=False))
    with TestClient(app) as client:
        response = client.get(f"/v1/calendar-feeds/{tenant}.ics")
        assert response.status_code == 200, response.text
        assert ids["interviews"] in response.text
        app.state.auth_mode = "oidc_jwt"
        app.state.token_validator = Mock()
        app.state.token_validator.validate.return_value = AuthenticatedPrincipal(
            ids["users"], tenant
        )
        response = client.get(
            "/v1/requisitions",
            headers={"Authorization": "Bearer validated", "X-Tenant-Id": "untrusted-tenant"},
        )
        assert response.status_code == 200, response.text
        assert [r["id"] for r in response.json()["items"]] == [ids["requisitions"]]
        assert client.get("/v1/requisitions").status_code == 403
        for update in ("revoked_at=now()", "revoked_at=NULL, expires_at=now()-interval '1 day'"):
            with setup.begin() as c:
                c.execute(
                    text(f"UPDATE calendar_subscriptions SET {update} WHERE tenant_id=:tenant"),
                    {"tenant": tenant},
                )
            assert client.get(f"/v1/calendar-feeds/{tenant}.ics").status_code == 404
    # Run the real verifier entry point with a real worker connection in the graph schema.
    _, runtime, _, _ = graph
    worker_url = runtime.url.set(
        username="talentflow_worker", password=make_url(os.environ["WORKER_DATABASE_URL"]).password
    )
    monkeypatch.setattr(
        audit_verify,
        "settings",
        SimpleNamespace(database_url=worker_url.render_as_string(hide_password=False)),
    )
    assert audit_verify.main([]) == 0


def test_no_context_rejects_writes_and_unverified_request_is_empty(graph):
    from types import SimpleNamespace

    _, _, sessions, _ = graph
    with sessions() as s:
        s.info["event_request"] = SimpleNamespace(state=SimpleNamespace())
        assert s.scalar(text("SELECT current_setting('app.tenant_id', true)")) == ""
        with pytest.raises(DBAPIError) as error:
            s.execute(
                text(
                    "INSERT INTO retention_policies (tenant_id,retention_days,updated_at) VALUES ('rls-a',1,now())"
                )
            )
        assert error.value.orig.sqlstate == "42501"


def test_offer_inbox_index_roundtrip_preserves_rls_and_rows(graph, monkeypatch):
    from sqlalchemy import inspect

    setup, _, sessions, ids = graph
    name = "ix_offers_tenant_status_id"

    def index():
        return next((i for i in inspect(setup).get_indexes("offers") if i["name"] == name), None)

    def own_offers():
        with sessions() as session:
            bind_tenant(session, "rls-a")
            return session.scalars(
                text("SELECT id FROM offers WHERE status='pending_approval' ORDER BY id")
            ).all()

    assert index() is not None
    assert index()["column_names"] == ["tenant_id", "status", "id"]
    assert own_offers() == [ids["rls-a"]["offers"]]
    _apply_revision(setup, "d211a002_offer_inbox_index", "downgrade")
    assert index() is None
    with setup.connect() as connection:
        assert connection.execute(
            text(
                "SELECT relrowsecurity,relforcerowsecurity FROM pg_class WHERE oid='offers'::regclass"
            )
        ).one() == (True, True)
        assert connection.scalar(text("SELECT count(*) FROM offers")) == 2
    assert own_offers() == [ids["rls-a"]["offers"]]
    _apply_revision(setup, "d211a002_offer_inbox_index", "upgrade")
    assert index()["column_names"] == ["tenant_id", "status", "id"]
    assert own_offers() == [ids["rls-a"]["offers"]]
