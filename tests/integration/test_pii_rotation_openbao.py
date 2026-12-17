"""AC5/AC7 on disposable real transit and migrated PostgreSQL only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from threading import Event

import pytest
from sqlalchemy import event, select
from sqlalchemy.orm import Session

from app.modules.attachments.infrastructure.filesystem_storage import LocalAttachmentStorage
from app.modules.candidates.infrastructure.pii_backfill import backfill_batch
from app.modules.candidates.infrastructure.pii_rotation import (
    destroy,
    finalize,
    remaining,
    rewrap_batch,
    rotate,
)
from app.modules.candidates.persistence import CandidateCase, CandidateDataKey
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.organization.persistence import Requisition
from app.modules.retention.infrastructure.sqlalchemy_repository import SqlAlchemyRetentionRepository
from app.shared.crypto.factory import build_operator_key_service
from app.shared.crypto.ports import (
    KeyDestroyed,
    KeyServiceUnavailable,
    PiiIntegrityError,
    key_names,
)
from app.shared.settings import Settings
from tests.integration.test_pii_expand_openbao import graph as postgres_graph
from tests.integration.test_pii_expand_openbao import legacy
from tests.integration.test_pii_openbao import bao as disposable_bao

bao = disposable_bao
graph = postgres_graph
pytestmark = pytest.mark.pii_openbao
PII_SCHEMA_REVISION = "d214a001"


def snapshot(row):
    return (
        row.first_name_enc,
        row.last_name_enc,
        row.email_enc,
        row.email_bidx,
        row.name_tokens_bidx,
    )


def test_rotation_concurrent_reads_writes_resume_finalize(graph, bao):
    setup, _, tenants, user, job = graph
    api, rotator, rewrapper = (bao[1][r] for r in ("tf-api", "tf-key-rotate", "tf-rewrap"))
    tenant = tenants[0]
    with Session(setup) as s, s.begin():
        ids = [legacy(s, tenant, user, job) for _ in range(3)]
        assert backfill_batch(s, api) == 3
    with Session(setup) as s:
        before = {i: snapshot(s.get(CandidateCase, i)) for i in ids}
        old = s.get(CandidateDataKey, ids[0]).wrapped_dek
        plaintext = api.unwrap_deks(tenant, [old])[0]
        assert rotate(s, rotator, tenant) == 2
        s.commit()
        with pytest.raises(ValueError, match="grace"):
            finalize(s, rotator, tenant, grace_seconds=60)
        s.rollback()
        with pytest.raises(ValueError, match="incomplete"):
            finalize(s, rotator, tenant, grace_seconds=0)
        s.rollback()
        assert rewrap_batch(s, rewrapper, tenant, 2, batch_size=1) == 1
        s.rollback()  # Interrupted batch.
        assert remaining(s, tenant, 2) == 3
        s.rollback()
    ready, release = Event(), Event()

    class Paused:
        def rewrap(self, tenant, wraps):
            result = rewrapper.rewrap(tenant, wraps)
            ready.set()
            assert release.wait(20)
            return result

    def batch():
        with Session(setup) as s, s.begin():
            return rewrap_batch(s, Paused(), tenant, 2, batch_size=1)

    with ThreadPoolExecutor(max_workers=1) as pool:
        task = pool.submit(batch)
        try:
            assert ready.wait(20)
            with Session(setup) as reader:
                wraps = reader.scalars(
                    select(CandidateDataKey.wrapped_dek).where(CandidateDataKey.tenant_id == tenant)
                ).all()
                assert len(api.unwrap_deks(tenant, wraps)) == 3
                # Another job skips the locked case and still commits useful work.
                assert rewrap_batch(reader, rewrapper, tenant, 2, batch_size=1) == 1
                reader.commit()
                # A new candidate commits while the first batch is still running.
                added = legacy(reader, tenant, user, job)
                assert backfill_batch(reader, api) == 1
                reader.commit()
                assert reader.get(CandidateDataKey, added).kek_version == 2
        finally:
            release.set()
        assert task.result(timeout=20) == 1
    with Session(setup) as s:
        assert rewrap_batch(s, rewrapper, tenant, 2) == 1
        s.commit()
        assert rewrap_batch(s, rewrapper, tenant, 2) == 0
        for i in ids:
            assert snapshot(s.get(CandidateCase, i)) == before[i]
        assert api.unwrap_deks(tenant, [s.get(CandidateDataKey, ids[0]).wrapped_dek]) == [plaintext]
        # Equality/search inputs stay pinned on the HMAC key, independently of KEK version.
        row = s.get(CandidateCase, ids[0])
        from app.modules.candidates.domain.pii_terms import email_input, name_input, name_tokens

        pii = CandidatePiiVault(s, api).open_cases(tenant, [row])[row.id]
        assert api.blind_index(tenant, [email_input(pii["email"])])[0] == row.email_bidx
        assert (
            api.blind_index(
                tenant, [name_input(t) for t in name_tokens(pii["first_name"], pii["last_name"])]
            )
            == row.name_tokens_bidx
        )
        assert finalize(s, rotator, tenant, grace_seconds=0) == 2
        s.commit()
    with pytest.raises((PiiIntegrityError, KeyServiceUnavailable)):
        api.unwrap_deks(tenant, [old])


@pytest.mark.parametrize("first", ["rewrap", "purge"])
def test_purge_and_rewrap_never_resurrect_key(graph, bao, tmp_path, first):
    setup, _, tenants, user, job = graph
    tenant = tenants[0]
    api, rotator, rewrapper = (bao[1][r] for r in ("tf-api", "tf-key-rotate", "tf-rewrap"))
    with Session(setup) as s, s.begin():
        case = legacy(s, tenant, user, job)
        backfill_batch(s, api)
        rotate(s, rotator, tenant)
    ready, release, started = Event(), Event(), Event()

    def purge(s):
        return SqlAlchemyRetentionRepository(
            s, attachment_storage=LocalAttachmentStorage(str(tmp_path))
        ).purge_due(tenant_id=tenant, now=datetime.now(UTC))

    def owner():
        with Session(setup) as s, s.begin():
            if first == "rewrap":
                assert rewrap_batch(s, rewrapper, tenant, 2) == 1
            else:
                assert purge(s) == [case]
            ready.set()
            assert release.wait(20)

    def contender():
        assert ready.wait(20)
        with Session(setup) as s, s.begin():

            def executing(conn, cursor, statement, params, context, many):
                if "FOR UPDATE" in statement:
                    started.set()

            event.listen(s.connection(), "before_cursor_execute", executing)
            if first == "rewrap":
                assert purge(s) == [case]
            else:
                assert rewrap_batch(s, rewrapper, tenant, 2) == 0
                assert remaining(s, tenant, 2) == 1  # Skipping is not completion.

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(owner), pool.submit(contender)
        try:
            assert started.wait(20)
            if first == "purge":
                b.result(timeout=20)
        finally:
            release.set()
        a.result(timeout=20)
        b.result(timeout=20)
    with Session(setup) as s:
        assert rewrap_batch(s, rewrapper, tenant, 2) == 0
        assert s.get(CandidateDataKey, case) is None
        assert s.get(CandidateCase, case).anonymized_at is not None


def test_destroy_saved_wraps_and_restored_db_cannot_decrypt_other_tenant_survives(graph, bao):
    setup, _, tenants, user, job = graph
    api, purge = bao[1]["tf-api"], bao[1]["tf-tenant-purge"]
    with Session(setup) as s, s.begin():
        a = legacy(s, tenants[0], user, job)
        bjob = s.scalar(select(Requisition.id).where(Requisition.tenant_id == tenants[1]))
        b = legacy(s, tenants[1], user, bjob)
        backfill_batch(s, api)
    with Session(setup) as s:
        saved = s.get(CandidateDataKey, a).wrapped_dek
        bwrap = s.get(CandidateDataKey, b).wrapped_dek
        bplain = api.unwrap_deks(tenants[1], [bwrap])
        bindex = api.blind_index(tenants[1], [b"email\x1fsynthetic@example.test"])
        destroy(s, purge, tenants[0])
        # A saved DB wrap restored to the live DB cannot restore deleted transit material.
        s.get(CandidateDataKey, a).wrapped_dek = saved
        s.commit()
        for name in key_names(tenants[0]):
            assert purge._request("GET", f"keys/{name}", missing_ok=True) is None
        with pytest.raises((KeyDestroyed, PiiIntegrityError)):
            api.unwrap_deks(tenants[0], [s.get(CandidateDataKey, a).wrapped_dek])
        with pytest.raises(KeyDestroyed):
            api.blind_index(tenants[0], [b"name\x1fsynthetic"])
        destroy(s, purge, tenants[0])  # Retry does not provision either key.
        assert api.unwrap_deks(tenants[1], [bwrap]) == bplain
        assert api.blind_index(tenants[1], [b"email\x1fsynthetic@example.test"]) == bindex


def test_operator_login_enforces_exact_short_lived_policy(bao, monkeypatch):
    client = bao[1]["tf-key-rotate"]
    monkeypatch.setenv("OPENBAO_ROLE_ID", client._role_id)
    monkeypatch.setenv("OPENBAO_SECRET_ID", client._secret_id)
    settings = Settings(
        key_service_backend="openbao",
        openbao_addr=client._client.base_url.scheme
        + "://"
        + client._client.base_url.netloc.decode(),
    )
    service = build_operator_key_service(settings, "tf-key-rotate")
    try:
        assert service._operator_token and not service._role_id and not service._secret_id
    finally:
        service.close()
    with pytest.raises(KeyServiceUnavailable):
        build_operator_key_service(settings, "tf-tenant-purge")


def test_operator_cli_app_role_binds_rls_and_records_audit(graph, bao, monkeypatch):
    from app.modules.audit.persistence import AuditEvent
    from app.workers.pii_keys import main

    setup, sessions, tenants, _, _ = graph
    tenant = tenants[0]
    monkeypatch.setenv(
        "DATABASE_URL", sessions.kw["bind"].url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv(
        "OPENBAO_ADDR", str(bao[1]["tf-key-rotate"]._client.base_url).removesuffix("/v1/")
    )
    monkeypatch.setenv("KEY_SERVICE_BACKEND", "openbao")
    monkeypatch.setenv("PII_REWRAP_GRACE_SECONDS", "0")
    for command, role in [
        ("rotate", "tf-key-rotate"),
        ("finalize-rotation", "tf-key-rotate"),
        ("destroy-tenant", "tf-tenant-purge"),
    ]:
        monkeypatch.setenv("OPENBAO_ROLE_ID", bao[1][role]._role_id)
        monkeypatch.setenv("OPENBAO_SECRET_ID", bao[1][role]._secret_id)
        monkeypatch.setattr("builtins.input", lambda prompt: tenant)
        assert main([command, "--tenant", tenant, "--operator", "test-operator"]) == 0
    with Session(setup) as s:
        events = s.scalars(
            select(AuditEvent).where(AuditEvent.tenant_id == tenant).order_by(AuditEvent.seq)
        ).all()
        assert [e.action for e in events] == [
            "pii.kek.rotated",
            "pii.kek.min_decryption_raised",
            "pii.tenant.keys_destroyed",
        ]
        assert all(e.actor_id == "test-operator" for e in events)
        assert all(set(e.metadata_json) <= {"version"} for e in events)


@pytest.mark.parametrize("all_tenants", [False, True])
def test_provision_after_shred_keeps_both_keys_absent(graph, bao, monkeypatch, capsys, all_tenants):
    from app.workers.pii_keys import main

    setup, sessions, tenants, _, _ = graph
    tenant, other = tenants
    root, clients, _ = bao
    other_key = clients["tf-api"].generate_dek(other)
    with Session(setup) as s:
        destroy(s, clients["tf-tenant-purge"], tenant)
    provision = clients["tf-key-provision"]
    monkeypatch.setenv(
        "DATABASE_URL", sessions.kw["bind"].url.render_as_string(hide_password=False)
    )
    monkeypatch.setenv("OPENBAO_ADDR", str(provision._client.base_url).removesuffix("/v1/"))
    monkeypatch.setenv("KEY_SERVICE_BACKEND", "openbao")
    monkeypatch.setenv("OPENBAO_PROVISION_ROLE_ID", provision._role_id)
    monkeypatch.setenv("OPENBAO_PROVISION_SECRET_ID", provision._secret_id)
    if all_tenants:
        assert main(["provision", "--all"]) == 0
        assert "Skipped destroyed tenants: 1" in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit) as error:
            main(["provision", "--tenant", tenant])
        assert error.value.code == 2
        assert "Tenant key destruction has been requested" in capsys.readouterr().err
    for name in key_names(tenant):
        assert root._request("GET", f"keys/{name}", missing_ok=True) is None
    assert clients["tf-api"].unwrap_deks(other, [other_key.wrapped]) == [other_key.plaintext]
