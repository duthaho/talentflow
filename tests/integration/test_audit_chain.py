import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, delete, event, inspect, select, text, update
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

import app.shared.models  # noqa: F401
from app.modules.audit.infrastructure.chain import GENESIS, append_audit, row_hash, verify_tenant
from app.modules.audit.infrastructure.models import AuditChainHead, AuditEvent
from app.modules.organization.persistence import Tenant
from app.shared.database import Base
from app.workers import audit_verify
from tests.postgres import migrate_schema


def test_hash_format_vector():
    row = AuditEvent(
        id="event",
        tenant_id="tenant",
        seq=1,
        prev_hash=GENESIS,
        actor_id="actor",
        action="test",
        aggregate_type="case",
        aggregate_id="case-id",
        correlation_id="corr",
        metadata_json={"z": [True, None, 1.0], "a": "é"},
        created_at=datetime(2026, 1, 1, 7, tzinfo=timezone(timedelta(hours=7))),
    )
    # SHA-256 of 64 ASCII zeroes followed by this literal (no whitespace):
    # ["event","tenant",1,"actor","test","case","case-id","corr",
    # {"a":"\u00e9","z":[true,null,1.0]},"2026-01-01T00:00:00.000000+00:00"]
    expected = "24b8de66edf5287974f177f9d5dcbf728d4fc1112ba03c6f5a0f2d168c70793e"
    assert row_hash(row) == expected
    row.metadata_json = {"a": "é", "z": [True, None, 1.0]}
    row.created_at = datetime(2026, 1, 1)  # Legacy naive timestamps mean UTC.
    assert row_hash(row) == expected


@pytest.fixture(params=["sqlite", "postgresql"])
def database(request, tmp_path):
    if request.param == "sqlite":
        engine = create_engine(f"sqlite:///{tmp_path / 'audit.db'}")
        yield engine
        engine.dispose()
        return
    url = os.environ.get("DUTH70_TEST_POSTGRES_URL") or os.environ.get("DUTH59_TEST_POSTGRES_URL")
    if not url:
        pytest.skip("Set DUTH70_TEST_POSTGRES_URL to run PostgreSQL integrity tests")
    admin = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    schema = "audit_test_" + uuid4().hex
    with admin.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    scoped_url = make_url(os.environ["MIGRATION_DATABASE_URL"]).update_query_dict(
        {"options": f"-csearch_path={schema}"}
    )
    engine = create_engine(scoped_url)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


@pytest.fixture
def sessions(database):
    if database.dialect.name == "postgresql":
        migrate_schema(database)
    else:
        Base.metadata.create_all(database)
    runtime = database
    if database.dialect.name == "postgresql":
        runtime = create_engine(
            make_url(
                os.environ.get("DUTH70_TEST_POSTGRES_URL") or os.environ["DUTH59_TEST_POSTGRES_URL"]
            ).update_query_dict(database.url.query)
        )
    factory = sessionmaker(runtime, autoflush=False)
    with factory.begin() as session:
        session.add_all([Tenant(id="a", name="A", slug="a"), Tenant(id="b", name="B", slug="b")])
    yield factory
    if runtime is not database:
        runtime.dispose()


def append(session, tenant="a", **overrides):
    return append_audit(
        session,
        **(
            dict(
                tenant_id=tenant,
                actor_id="actor",
                action="test",
                aggregate_type="test",
                aggregate_id="aggregate",
                correlation_id="correlation",
                metadata_json={"nested": {"z": [1, True, None], "a": "é"}},
            )
            | overrides
        ),
    )


@pytest.mark.parametrize(
    "tamper,seq,reason",
    [
        ("none", None, None),
        ("field", 2, "modified"),
        ("metadata", 2, "modified"),
        ("middle", 2, "deleted"),
        ("head", 3, "truncated"),
        ("all", 1, "truncated"),
        ("link", 2, "previous hash mismatch"),
        ("head_hash", 3, "chain head mismatch"),
        ("missing_head", 4, "missing chain head"),
    ],
)
def test_integrity_and_tenant_isolation(sessions, tamper, seq, reason):
    with sessions.begin() as session:
        for _ in range(3):
            append(session)
        first_other = append(session, "b")
        assert first_other.seq == 1
        assert first_other.prev_hash == GENESIS
    with sessions.begin() as session:
        target = (AuditEvent.tenant_id == "a", AuditEvent.seq == 2)
        if tamper == "field":
            session.execute(update(AuditEvent).where(*target).values(actor_id="edited"))
        elif tamper == "metadata":
            session.execute(
                update(AuditEvent).where(*target).values(metadata_json={"changed": True})
            )
        elif tamper in {"middle", "head", "all"}:
            condition = [AuditEvent.tenant_id == "a"]
            if tamper != "all":
                condition.append(AuditEvent.seq == (2 if tamper == "middle" else 3))
            session.execute(delete(AuditEvent).where(*condition))
        elif tamper == "link":
            session.execute(update(AuditEvent).where(*target).values(prev_hash=GENESIS))
        elif tamper == "head_hash":
            session.execute(
                update(AuditChainHead).where(AuditChainHead.tenant_id == "a").values(hash=GENESIS)
            )
        elif tamper == "missing_head":
            session.execute(delete(AuditChainHead).where(AuditChainHead.tenant_id == "a"))
    with sessions() as session:
        assert verify_tenant(session, "b") is None
        result = verify_tenant(session, "a")
        if seq is None:
            assert result is None
        else:
            assert result[0] == seq
            assert reason in result[1]


def test_rollback_and_repeated_append(sessions):
    with sessions() as session:
        append(session)
        session.rollback()
    with sessions.begin() as session:
        first = append(session)
        second = append(session)
        assert (first.seq, second.seq) == (1, 2)
        assert second.prev_hash == first.hash
    with sessions() as session:
        assert verify_tenant(session, "a") is None


def test_parallel_writers_postgresql(sessions, database):
    if database.dialect.name != "postgresql":
        pytest.skip("Real transaction serialization requires PostgreSQL")
    barrier = Barrier(8)

    def writer(index):
        barrier.wait(timeout=15)
        with sessions.begin() as session:
            for _ in range(4):
                append(session, actor_id=f"writer-{index}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(writer, range(8)))
    with sessions() as session:
        assert list(session.scalars(select(AuditEvent.seq).order_by(AuditEvent.seq))) == list(
            range(1, 33)
        )
        assert verify_tenant(session, "a") is None


def test_cli_exit_codes_and_tenant_filter(sessions, database, monkeypatch, capsys):
    monkeypatch.setattr(
        audit_verify,
        "settings",
        SimpleNamespace(database_url=sessions.kw["bind"].url.render_as_string(hide_password=False)),
    )
    with sessions.begin() as session:
        append(session)
        append(session, "b")
    assert audit_verify.main([]) == 0
    assert "intact" in capsys.readouterr().out
    with sessions.begin() as session:
        session.execute(delete(AuditEvent).where(AuditEvent.tenant_id == "a"))
    assert audit_verify.main(["--tenant", "b"]) == 0
    assert audit_verify.main([]) == 1
    assert "tenant=a seq=1: truncated at the head" in capsys.readouterr().out


def test_verifier_snapshot_during_concurrent_commit(sessions, database, monkeypatch):
    if database.dialect.name != "postgresql":
        pytest.skip("PostgreSQL repeatable-read snapshot contract")
    with sessions.begin() as session:
        append(session)
    reader_engine = create_engine(sessions.kw["bind"].url)
    committed = []

    @event.listens_for(reader_engine, "before_cursor_execute")
    def append_between_row_and_head_reads(connection, cursor, statement, params, context, many):
        if "FROM audit_chain_heads" in statement and "UNION" not in statement and not committed:
            with sessions.begin() as writer:
                append(writer)
            committed.append(True)

    monkeypatch.setattr(audit_verify, "build_engine", lambda *args, **kwargs: reader_engine)
    assert audit_verify.main(["--tenant", "a"]) == 0
    assert committed == [True]


def test_upgrade_backfill_and_reversible_downgrade(database, monkeypatch):
    monkeypatch.setenv("MIGRATION_DATABASE_URL", database.url.render_as_string(hide_password=False))
    config = Config()
    config.set_main_option("script_location", "migrations")
    command.upgrade(config, "d64a001")
    with database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO tenants (id,name,slug,created_at) VALUES ('a','A','a',CURRENT_TIMESTAMP)"
            )
        )
        for event_id in ("z", "a", "m"):
            connection.execute(
                text(
                    "INSERT INTO audit_events (id,tenant_id,actor_id,action,aggregate_type,aggregate_id,correlation_id,metadata_json,created_at) "
                    "VALUES (:id,'a','actor','test','test','aggregate','correlation',:metadata,:timestamp)"
                ),
                {
                    "id": event_id,
                    "metadata": '{"z":1,"a":"é"}',
                    "timestamp": datetime(2026, 1, 1, tzinfo=UTC),
                },
            )
    command.upgrade(config, "d216a001")
    with sessionmaker(database)() as session:
        rows = list(session.scalars(select(AuditEvent).order_by(AuditEvent.seq)))
        assert [row.id for row in rows] == ["a", "m", "z"]
        assert [row.seq for row in rows] == [1, 2, 3]
        assert all(row.hash == row_hash(row) for row in rows)
        assert verify_tenant(session, "a") is None
    command.downgrade(config, "d64a001")
    assert "seq" not in {column["name"] for column in inspect(database).get_columns("audit_events")}
    assert not inspect(database).has_table("audit_chain_heads")
    command.upgrade(config, "d216a001")
    with sessionmaker(database)() as session:
        assert verify_tenant(session, "a") is None
