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
