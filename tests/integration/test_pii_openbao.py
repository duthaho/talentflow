"""Acceptance tests use only a run-owned OpenBao, never a shared service."""

import base64
import io
import os
import subprocess
import tarfile
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.main import create_app
from app.modules.organization.persistence import Tenant
from app.shared.crypto.openbao import OpenBaoKeyService
from app.shared.crypto.ports import (
    KeyAccessDenied,
    KeyDestroyed,
    KeyServiceUnavailable,
    PiiIntegrityError,
    key_names,
)
from app.shared.settings import Settings

pytestmark = pytest.mark.pii_openbao


@pytest.fixture(scope="module")
def bao():
    project = os.environ.get("PII_OPENBAO_TEST_PROJECT")
    if not project:
        pytest.skip("Set PII_OPENBAO_TEST_PROJECT to a disposable Compose project")
    if not project.startswith("duth212-"):
        pytest.fail("Acceptance tests require a run-owned duth212- Compose project")
    command = ["docker", "compose", "-p", project]
    if os.environ.get("PII_OPENBAO_COMPOSE_FILE"):
        command += ["-f", os.environ["PII_OPENBAO_COMPOSE_FILE"]]

    def compose(*args):
        return subprocess.check_output([*command, *args], stderr=subprocess.PIPE, text=True)

    # A single in-memory transfer avoids repeated helper containers. Never print it.
    bundle = subprocess.check_output(
        [
            *command,
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--entrypoint",
            "tar",
            "openbao-init",
            "-cf",
            "-",
            "/init/material",
            "/credentials",
        ],
        stderr=subprocess.PIPE,
    )
    archive = tarfile.open(fileobj=io.BytesIO(bundle))

    def read(path):
        return archive.extractfile(path.lstrip("/")).read().decode().strip()

    address = os.environ.get("PII_OPENBAO_TEST_ADDR", "http://127.0.0.1:8200")
    material = read("/init/material")
    token = next(
        line.split(":", 1)[1].strip()
        for line in material.splitlines()
        if line.startswith("Initial Root Token:")
    )
    root = OpenBaoKeyService(address=address, token=token)
    clients = {}
    for role in ("tf-api", "tf-key-provision", "tf-notification", "tf-rewrap"):
        clients[role] = OpenBaoKeyService(
            address=address,
            role_id=read(f"/credentials/{role}/role_id"),
            secret_id=read(f"/credentials/{role}/secret_id"),
        )
    for role in ("tf-key-rotate", "tf-tenant-purge"):
        role_id = root._send("GET", f"auth/approle/role/{role}/role-id", token=token)["data"][
            "role_id"
        ]
        secret_id = root._send(
            "POST", f"auth/approle/role/{role}/secret-id", payload={}, token=token
        )["data"]["secret_id"]
        clients[role] = OpenBaoKeyService(address=address, role_id=role_id, secret_id=secret_id)
    yield root, clients, compose
    root.close()
    for client in clients.values():
        client.close()


def test_provision_role_can_create_keys_idempotently(bao):
    root, clients, _ = bao
    tenant = str(uuid4())
    provision = clients["tf-key-provision"]
    provision.provision_tenant_keys(tenant)
    provision.provision_tenant_keys(tenant)
    for name, kind in zip(key_names(tenant), ("aes256-gcm96", "hmac"), strict=True):
        config = root._request("GET", f"keys/{name}")["data"]
        assert config["type"] == kind
        assert not config["exportable"] and not config["allow_plaintext_backup"]
        assert not config["deletion_allowed"] and config["auto_rotate_period"] == 0


def safe_payload(kind):
    return {
        "type": kind,
        "exportable": False,
        "allow_plaintext_backup": False,
        "auto_rotate_period": "0",
        **({"key_size": "32"} if kind == "hmac" else {}),
    }


def test_provision_hostile_upsert_cannot_change_existing_keys(bao):
    root, clients, _ = bao
    tenant = str(uuid4())
    provision = clients["tf-key-provision"]
    provision.provision_tenant_keys(tenant)
    root.rotate_kek(tenant)
    root._request(
        "POST",
        f"keys/{key_names(tenant)[0]}/config",
        {"min_decryption_version": 2, "auto_rotate_period": "720h"},
    )
    for name, hostile_kind in zip(key_names(tenant), ("hmac", "aes256-gcm96"), strict=True):
        before = root._request("GET", f"keys/{name}")["data"]
        provision._request("POST", f"keys/{name}", safe_payload(hostile_kind))
        after = root._request("GET", f"keys/{name}")["data"]
        for field in ("type", "latest_version", "min_decryption_version", "auto_rotate_period"):
            assert before[field] == after[field]


@pytest.mark.parametrize("kind", ["aes256-gcm96", "hmac"])
@pytest.mark.parametrize(
    "method,suffix",
    [
        ("POST", "/rotate"),
        ("POST", "/config"),
        ("POST", "/trim"),
        ("POST", "/import"),
        ("POST", "/import_version"),
        ("POST", "/soft-delete-restore"),
        ("DELETE", ""),
        ("DELETE", "/soft-delete"),
        ("GET", ""),
        ("LIST", "list"),
        ("GET", "export"),
        ("GET", "backup"),
        ("POST", "restore"),
    ],
)
def test_provision_denies_nested_and_read_operations(bao, kind, method, suffix):
    root, clients, _ = bao
    tenant = str(uuid4())
    clients["tf-key-provision"].provision_tenant_keys(tenant)
    name = key_names(tenant)[kind == "hmac"]
    path = f"keys/{name}{suffix}"
    if suffix == "list":
        path = "keys"
    elif suffix == "export":
        path = f"export/encryption-key/{name}"
    elif suffix in ("backup", "restore"):
        path = f"{suffix}/{name}"
    before = root._request("GET", f"keys/{name}")["data"]["latest_version"]
    with pytest.raises(KeyAccessDenied):
        clients["tf-key-provision"]._request(method, path, safe_payload(kind))
    assert root._request("GET", f"keys/{name}")["data"]["latest_version"] == before


@pytest.mark.parametrize(
    "change",
    [
        {"exportable": True},
        {"allow_plaintext_backup": True},
        {"auto_rotate_period": "24h"},
        {"key_size": "64"},
        {"key_size": 32},
        {"type": "chacha20-poly1305"},
        {"derived": True},
        {"type": None},
        {"exportable": None},
        {"allow_plaintext_backup": None},
        {"auto_rotate_period": None},
    ],
)
def test_provision_rejects_unsafe_or_missing_creation_parameters(bao, change):
    _, clients, _ = bao
    payload = safe_payload("hmac") | change
    payload = {key: value for key, value in payload.items() if value is not None}
    with pytest.raises(KeyAccessDenied):
        clients["tf-key-provision"]._request("POST", f"keys/tf-hmac-{uuid4()}", payload)


def test_provision_upsert_does_not_restore_soft_deleted_key(bao):
    root, clients, _ = bao
    tenant = str(uuid4())
    clients["tf-key-provision"].provision_tenant_keys(tenant)
    key = clients["tf-api"].generate_dek(tenant)
    root._request("DELETE", f"keys/{key_names(tenant)[0]}/soft-delete")
    clients["tf-key-provision"].provision_tenant_keys(tenant)
    with pytest.raises((KeyDestroyed, PiiIntegrityError)):
        clients["tf-api"].unwrap_deks(tenant, [key.wrapped])


@pytest.mark.parametrize("kind", ["aes256-gcm96", "hmac"])
def test_operator_policies_reject_glob_trap_and_restore(bao, kind):
    root, clients, _ = bao
    tenant = str(uuid4())
    clients["tf-key-provision"].provision_tenant_keys(tenant)
    name = key_names(tenant)[kind == "hmac"]
    purge, rotate = clients["tf-tenant-purge"], clients["tf-key-rotate"]
    before = root._request("GET", f"keys/{name}")["data"]["latest_version"]
    for suffix in ("rotate", "soft-delete-restore"):
        with pytest.raises(KeyAccessDenied):
            purge._request("POST", f"keys/{name}/{suffix}", {})
    with pytest.raises(KeyAccessDenied):
        rotate._request("POST", f"keys/{name}/soft-delete-restore", {})
    new_name = key_names(str(uuid4()))[kind == "hmac"]
    with pytest.raises(KeyAccessDenied):
        rotate._request("POST", f"keys/{new_name}", {})
    assert root._request("GET", f"keys/{new_name}", missing_ok=True) is None
    if kind == "hmac":
        with pytest.raises(KeyAccessDenied):
            rotate._request("POST", f"keys/{name}/rotate", {})
        assert root._request("GET", f"keys/{name}")["data"]["latest_version"] == before
    else:
        rotate.rotate_kek(tenant)
        assert root.kek_versions(tenant).latest == before + 1
        rotate.retire_kek_versions(tenant, 2)
    # Allowed purge operations still work under the narrowed policy.
    purge._request("POST", f"keys/{name}/config", {"deletion_allowed": True})
    purge._request("DELETE", f"keys/{name}")
    assert root._request("GET", f"keys/{name}", missing_ok=True) is None


def test_real_tenant_create_provisions_only_the_inserted_uuid(bao, monkeypatch):
    root, clients, _ = bao
    provision = clients["tf-key-provision"]
    monkeypatch.setenv("OPENBAO_PROVISION_ROLE_ID", provision._role_id)
    monkeypatch.setenv("OPENBAO_PROVISION_SECRET_ID", provision._secret_id)
    app = create_app(
        "sqlite://",
        app_settings=Settings(
            key_service_backend="openbao",
            openbao_addr=os.environ.get("PII_OPENBAO_TEST_ADDR", "http://127.0.0.1:8200"),
        ),
    )
    with TestClient(app) as client:
        payload = {"name": "Synthetic", "slug": "provision-success", "admin_id": "admin"}
        response = client.post("/v1/tenants", json=payload)
        assert response.status_code == 201
        tenant_id = response.json()["id"]
        assert client.post("/v1/tenants", json=payload).status_code == 409
        with app.state.session_factory() as session:
            assert session.scalars(select(Tenant.id)).all() == [tenant_id]
        for name in key_names(tenant_id):
            assert root._request("GET", f"keys/{name}")["data"]["latest_version"] == 1


def test_transit_and_safe_parameters_and_policy(bao):
    root, clients, _ = bao
    tenant = str(uuid4())
    # Isolate transit acceptance from the separately tested provision ACL contract.
    root.provision_tenant_keys(tenant)
    api = clients["tf-api"]
    kek, hmac_name = key_names(tenant)
    for name in (kek, hmac_name):
        config = root._request("GET", f"keys/{name}")["data"]
        assert not config["exportable"] and not config["allow_plaintext_backup"]
        assert not config["deletion_allowed"]
        assert config["auto_rotate_period"] == 0
    assert root._request("GET", f"keys/{kek}")["data"]["type"] == "aes256-gcm96"
    assert root._request("GET", f"keys/{hmac_name}")["data"]["type"] == "hmac"
    a, b = api.generate_dek(tenant), api.generate_dek(tenant)
    assert api.unwrap_deks(tenant, [a.wrapped, b.wrapped]) == [a.plaintext, b.plaintext]
    assert clients["tf-notification"].unwrap_deks(tenant, [a.wrapped]) == [a.plaintext]
    inputs = [b"email\x1fsynthetic@example.test", b"name\x1fexample"]
    indexes = api.blind_index(tenant, inputs)
    assert len(indexes) == 2 and all(len(v) == 32 for v in indexes)
    # Disposable negative setup: even a newer HMAC version must not change pinned indexes.
    root._request("POST", f"keys/{hmac_name}/rotate", {})
    assert api.blind_index(tenant, inputs) == indexes
    for method, path, payload in [
        ("POST", f"keys/{kek}/rotate", {}),
        ("POST", f"keys/{kek}/config", {"exportable": True}),
        ("DELETE", f"keys/{kek}", None),
        ("GET", f"export/encryption-key/{kek}", None),
        ("GET", f"backup/{kek}", None),
        ("POST", f"hmac/{kek}/sha2-256", {"input": base64.b64encode(b"x").decode()}),
    ]:
        with pytest.raises(KeyAccessDenied):
            api._request(method, path, payload)
    with pytest.raises(KeyAccessDenied):
        api.provision_tenant_keys(str(uuid4()))
    root.rotate_kek(tenant)
    updated = clients["tf-rewrap"].rewrap(tenant, [a.wrapped, b.wrapped])
    assert all(version == 2 for _, version in updated)
    assert api.unwrap_deks(tenant, [v for v, _ in updated]) == [a.plaintext, b.plaintext]
    assert api.blind_index(tenant, inputs) == indexes
    root.retire_kek_versions(tenant, 2)
    assert root.kek_versions(tenant) == (2, 2)
    with pytest.raises((PiiIntegrityError, KeyServiceUnavailable)):
        api.unwrap_deks(tenant, [a.wrapped])
    root.destroy_tenant_keys(tenant)
    with pytest.raises(KeyDestroyed):
        api.unwrap_deks(tenant, [updated[0][0]])


def test_restart_retains_keys_and_audit_redacts(bao):
    root, clients, compose = bao
    tenant = str(uuid4())
    root.provision_tenant_keys(tenant)
    api = clients["tf-api"]
    key = api.generate_dek(tenant)
    compose("restart", "openbao")
    # Unseal is deliberately confined to the init container.
    compose("run", "--rm", "-T", "openbao-init")
    assert api.unwrap_deks(tenant, [key.wrapped]) == [key.plaintext]
    audit = compose("exec", "-T", "openbao", "cat", "/openbao/logs/audit.log")
    assert base64.b64encode(key.plaintext).decode() not in audit
    assert key.wrapped not in audit
    assert '"type":"response"' in audit


def test_real_outage_readiness_and_tenant_atomicity(bao, monkeypatch):
    _, _, compose = bao
    monkeypatch.setenv("OPENBAO_PROVISION_ROLE_ID", "unused")
    monkeypatch.setenv("OPENBAO_PROVISION_SECRET_ID", "unused")
    app = create_app(
        "sqlite://",
        app_settings=Settings(
            key_service_backend="openbao",
            openbao_addr=os.environ.get("PII_OPENBAO_TEST_ADDR", "http://127.0.0.1:8200"),
        ),
    )
    compose("stop", "openbao")
    try:
        with TestClient(app) as client:
            ready = client.get("/health/ready")
            assert ready.status_code == 200 and ready.json()["status"] == "degraded"
            result = client.post(
                "/v1/tenants", json={"name": "Synthetic", "slug": "outage", "admin_id": "admin"}
            )
            assert result.status_code == 503
            assert result.json()["type"].endswith("#key-service-unavailable")
            assert result.headers["retry-after"] == "5"
            with app.state.session_factory() as session:
                assert session.scalar(select(func.count()).select_from(Tenant)) == 0
    finally:
        compose("start", "openbao")
        compose("run", "--rm", "-T", "openbao-init")
