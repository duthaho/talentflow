"""Maintenance guards and CLI behavior use durable SQLite transactions."""

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.modules.audit.persistence import AuditEvent
from app.modules.candidates.infrastructure.pii_rotation import (
    destroy,
    finalize,
    remaining,
    rewrap_batch,
    rotate,
)
from app.modules.candidates.persistence import CandidateCase, CandidateDataKey
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.organization.persistence import Tenant
from app.shared.crypto.memory import InMemoryKeyService
from app.shared.crypto.ports import DataKey, KeyVersionRetired, PiiIntegrityError
from app.shared.models import Base
from app.workers import pii_keys, pii_rewrap


@pytest.fixture
def graph(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'keys.db'}")
    Base.metadata.create_all(engine)
    service = InMemoryKeyService()
    tenant = str(uuid4())
    service.provision_tenant_keys(tenant)
    with Session(engine) as s, s.begin():
        s.add(Tenant(id=tenant, name="Test", slug=tenant))
        s.flush()
        case = str(uuid4())
        CandidatePiiVault(s, service).add(
            CandidateCase(
                id=case,
                tenant_id=tenant,
                requisition_id="job",
                created_by="staff",
            ),
            first_name="Synthetic",
            last_name="Candidate",
            email="synthetic@example.test",
        )
        stored = s.get(CandidateDataKey, case)
        key = DataKey(service.unwrap_deks(tenant, [stored.wrapped_dek])[0], stored.wrapped_dek)
    monkeypatch.setenv("DATABASE_URL", str(engine.url))
    monkeypatch.setenv("WORKER_DATABASE_URL", str(engine.url))
    yield engine, service, tenant, case, key
    engine.dispose()


def test_rotation_grace_resume_and_only_wrap_changes(graph):
    engine, service, tenant, case, old = graph
    with Session(engine) as s, s.begin():
        assert rotate(s, service, tenant) == 2
    with Session(engine) as s:
        with pytest.raises(ValueError, match="grace"):
            finalize(s, service, tenant, grace_seconds=60)
        s.rollback()
        with pytest.raises(ValueError, match="incomplete"):
            finalize(s, service, tenant, grace_seconds=0)
        s.rollback()
        assert rewrap_batch(s, service, tenant, 2) == 1
        s.rollback()  # Interrupted batch leaves the old wrapping intact.
        assert remaining(s, tenant, 2) == 1
        assert rewrap_batch(s, service, tenant, 2) == 1
        s.commit()
        assert rewrap_batch(s, service, tenant, 2) == 0
        key = s.get(CandidateDataKey, case)
        assert service.unwrap_deks(tenant, [key.wrapped_dek]) == [old.plaintext]
        assert finalize(s, service, tenant, grace_seconds=0) == 2
        s.commit()
        assert [a.action for a in s.scalars(select(AuditEvent).order_by(AuditEvent.seq))] == [
            "pii.kek.rotated",
            "pii.kek.min_decryption_raised",
        ]
    with pytest.raises(KeyVersionRetired):
        service.unwrap_deks(tenant, [old.wrapped])


def test_finalize_requires_matching_checkpoint_and_missing_key_blocks(graph):
    engine, service, tenant, case, _ = graph
    with Session(engine) as s:
        with pytest.raises(ValueError, match="checkpoint"):
            finalize(s, service, tenant, grace_seconds=0)
        s.rollback()
        rotate(s, service, tenant)
        s.commit()
        s.delete(s.get(CandidateDataKey, case))
        s.commit()
        with pytest.raises(ValueError, match="incomplete"):
            finalize(s, service, tenant, grace_seconds=0)
        assert service.kek_versions(tenant).min_decryption_version == 1


def test_destroy_commits_audit_before_external_failure_and_blocks_rotation(graph):
    engine, service, tenant, _, _ = graph

    def fail(tenant):
        with Session(engine) as check:
            assert check.scalar(select(AuditEvent.action)) == "pii.tenant.keys_destroyed"
        raise RuntimeError("Injected deletion failure")

    service.destroy_tenant_keys = fail
    with Session(engine) as s:
        with pytest.raises(RuntimeError):
            destroy(s, service, tenant)
        with pytest.raises(ValueError, match="destruction"):
            rotate(s, service, tenant)


def test_bad_rewrap_response_cannot_commit_version(graph):
    engine, service, tenant, case, _ = graph
    with Session(engine) as s:
        rotate(s, service, tenant)
        s.commit()
        service.rewrap = lambda *args: [("vault:v2:YQ==", 3)]
        with pytest.raises(PiiIntegrityError):
            rewrap_batch(s, service, tenant, 2)
        s.rollback()
        assert s.get(CandidateDataKey, case).kek_version == 1
    with pytest.raises(ValueError):
        rewrap_batch(None, service, tenant, 0)


def test_rewrap_cli_verify_rotate_finalize_and_confirmation(graph, monkeypatch, capsys):
    engine, service, tenant, _, _ = graph
    service.close = lambda: None
    monkeypatch.setattr(pii_keys, "build_operator_key_service", lambda *args: service)
    monkeypatch.setattr(pii_keys, "build_key_service", lambda *args, **kwargs: service)
    monkeypatch.setattr(pii_rewrap, "build_key_service", lambda *args: service)
    assert pii_keys.main(["provision", "--all"]) == 0
    assert pii_keys.main(["rotate", "--tenant", tenant, "--operator", "test-operator"]) == 0
    assert pii_rewrap.main(["--tenant", tenant, "--version", "2", "--verify"]) == 1
    assert pii_rewrap.main(["--tenant", tenant, "--version", "2", "--batch-size", "1"]) == 0
    assert pii_rewrap.main(["--tenant", tenant, "--version", "2", "--verify"]) == 0
    monkeypatch.setenv("PII_REWRAP_GRACE_SECONDS", "0")
    assert (
        pii_keys.main(["finalize-rotation", "--tenant", tenant, "--operator", "test-operator"]) == 0
    )
    with Session(engine) as s:
        assert s.scalar(select(AuditEvent).where(AuditEvent.action == "pii.dek.rewrap_completed"))
    monkeypatch.setattr("builtins.input", lambda prompt: "wrong")
    with pytest.raises(SystemExit):
        pii_keys.main(["destroy-tenant", "--tenant", tenant, "--operator", "test-operator"])
    monkeypatch.setattr("builtins.input", lambda prompt: tenant)
    assert pii_keys.main(["destroy-tenant", "--tenant", tenant, "--operator", "test-operator"]) == 0
    assert "verified absent" in capsys.readouterr().out


@pytest.mark.parametrize(
    "args", [["--tenant", "bad", "--version", "2"], ["--tenant", str(uuid4()), "--version", "0"]]
)
def test_invalid_cli(args):
    with pytest.raises(SystemExit):
        pii_rewrap.main(args)


@pytest.mark.parametrize(
    "lease,policies",
    [
        (901, ["tf-key-rotate"]),
        (0, ["tf-key-rotate"]),
        (900, ["root"]),
        (900, ["tf-api"]),
        (900, ["tf-key-rotate", "default"]),
    ],
)
def test_operator_rejects_wrong_policy_or_lease(monkeypatch, lease, policies):
    import httpx

    from app.shared.crypto import factory
    from app.shared.crypto.openbao import OpenBaoKeyService
    from app.shared.crypto.ports import KeyServiceUnavailable
    from app.shared.settings import Settings

    client = OpenBaoKeyService(
        address="http://bao.test",
        transport=httpx.MockTransport(
            lambda request: httpx.Response(
                200, json={"auth": {"lease_duration": lease, "policies": policies}}
            )
        ),
    )
    monkeypatch.setattr(factory, "build_key_service", lambda settings: client)
    with pytest.raises(KeyServiceUnavailable):
        factory.build_operator_key_service(Settings(key_service_backend="openbao"), "tf-key-rotate")
    assert client._client.is_closed


def test_operator_never_renews_expired_token(monkeypatch):
    import time

    import httpx

    from app.shared.crypto import factory
    from app.shared.crypto.openbao import OpenBaoKeyService
    from app.shared.crypto.ports import KeyServiceUnavailable
    from app.shared.settings import Settings

    calls = []

    def login(request):
        calls.append(request.url.path)
        return httpx.Response(
            200,
            json={
                "auth": {
                    "lease_duration": 900,
                    "policies": ["tf-key-rotate"],
                    "client_token": "synthetic",
                }
            },
        )

    client = OpenBaoKeyService(address="http://bao.test", transport=httpx.MockTransport(login))
    monkeypatch.setattr(factory, "build_key_service", lambda settings: client)
    service = factory.build_operator_key_service(
        Settings(key_service_backend="openbao"), "tf-key-rotate"
    )
    service._expires_at = time.monotonic() - 1
    with pytest.raises(KeyServiceUnavailable):
        service.kek_versions(str(uuid4()))
    assert calls == ["/v1/auth/approle/login"]
    service.close()


def test_destroy_retries_partial_delete_and_checks_both_404s():
    import httpx

    from app.shared.crypto.openbao import OpenBaoKeyService
    from app.shared.crypto.ports import KeyServiceUnavailable, key_names

    tenant = str(uuid4())
    names = key_names(tenant)
    present = set(names)
    failed = False
    reads = []

    def transit(request):
        nonlocal failed
        name = request.url.path.split("/")[4]
        if request.method == "GET":
            reads.append(name)
            return httpx.Response(200 if name in present else 404, json={"data": {}})
        if request.method == "DELETE":
            if name == names[1] and not failed:
                failed = True
                return httpx.Response(503)
            present.remove(name)
        return httpx.Response(204)

    service = OpenBaoKeyService(
        address="http://bao.test", token="synthetic", transport=httpx.MockTransport(transit)
    )
    with pytest.raises(KeyServiceUnavailable):
        service.destroy_tenant_keys(tenant)
    assert present == {names[1]}
    service.destroy_tenant_keys(tenant)
    assert not present
    assert reads[-2:] == list(names)
    service.close()


def test_missing_tenant_never_calls_key_service(graph):
    engine, service, _, _, _ = graph

    def forbidden(tenant):
        pytest.fail("Missing tenant must not reach OpenBao")

    service.rotate_kek = forbidden
    with Session(engine) as s, pytest.raises(ValueError, match="Tenant not found"):
        rotate(s, service, str(uuid4()))


def test_destroy_audit_commit_failure_prevents_key_deletion(graph, monkeypatch):
    engine, service, tenant, _, old = graph
    with Session(engine) as s:

        def fail_commit():
            raise RuntimeError("Audit unavailable")

        monkeypatch.setattr(s, "commit", fail_commit)
        with pytest.raises(RuntimeError, match="Audit unavailable"):
            destroy(s, service, tenant)
        s.rollback()
    assert service.unwrap_deks(tenant, [old.wrapped]) == [old.plaintext]
    with Session(engine) as s:
        assert s.scalar(select(AuditEvent)) is None


@pytest.mark.parametrize("operator", ["", " ", "x" * 129, "operator\nforged", "\u202eoperator"])
def test_operator_identity_rejects_empty_or_log_control_characters(operator):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        pii_keys.operator_id(operator)


def test_destroy_requires_confirmation_and_operator_before_credentials(monkeypatch):
    with pytest.raises(SystemExit):
        pii_keys.main(["destroy-tenant", "--tenant", str(uuid4())])

    def eof(prompt):
        raise EOFError

    monkeypatch.setattr("builtins.input", eof)
    with pytest.raises(SystemExit):
        pii_keys.main(["destroy-tenant", "--tenant", str(uuid4()), "--operator", "operator"])


def test_incomplete_rewrap_response_rolls_back(graph):
    engine, service, tenant, case, old = graph
    with Session(engine) as s:
        rotate(s, service, tenant)
        s.commit()
        service.rewrap = lambda *args: []
        with pytest.raises(PiiIntegrityError):
            rewrap_batch(s, service, tenant, 2)
        s.rollback()
        assert s.get(CandidateDataKey, case).wrapped_dek == old.wrapped


@pytest.mark.parametrize("all_tenants", [False, True])
def test_provision_refuses_destroyed_tenant_and_all_continues(
    graph, monkeypatch, capsys, all_tenants
):
    from unittest.mock import Mock

    engine, service, tenant, _, _ = graph
    active = str(uuid4())
    with Session(engine) as s:
        s.add(Tenant(id=active, name="Active", slug=active))
        s.commit()
        destroy(s, service, tenant)
    provision = Mock()
    service.provision_tenant_keys = provision
    service.close = lambda: None
    monkeypatch.setattr(pii_keys, "build_key_service", lambda *args, **kwargs: service)
    if all_tenants:
        assert pii_keys.main(["provision", "--all"]) == 0
        provision.assert_called_once_with(active)
        assert "Skipped destroyed tenants: 1" in capsys.readouterr().out
    else:
        with pytest.raises(SystemExit) as error:
            pii_keys.main(["provision", "--tenant", tenant])
        assert error.value.code == 2
        assert "Tenant key destruction has been requested" in capsys.readouterr().err
        provision.assert_not_called()
