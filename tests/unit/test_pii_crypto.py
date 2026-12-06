import base64
import json
import pickle
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from sqlalchemy import func, select

from app.main import create_app
from app.modules.candidates.domain.pii_terms import (
    EmailQuery,
    EmptyCandidateQuery,
    NameQuery,
    email_input,
    mask_email,
    name_input,
    name_tokens,
    normalize_email,
    parse_candidate_query,
)
from app.modules.organization.persistence import Tenant
from app.shared.crypto import openbao
from app.shared.crypto.envelope import associated_data, open_value, seal
from app.shared.crypto.memory import InMemoryKeyService
from app.shared.crypto.openbao import OpenBaoKeyService
from app.shared.crypto.ports import (
    DataKey,
    KeyAccessDenied,
    KeyDestroyed,
    KeyServiceUnavailable,
    KeyVersionRetired,
    PiiIntegrityError,
    key_names,
    wrap_version,
)
from app.shared.settings import Settings


@pytest.fixture
def tenant():
    return str(uuid4())


def test_memory_semantics(tenant):
    service = InMemoryKeyService()
    service.provision_tenant_keys(tenant)
    key = service.generate_dek(tenant)
    service.provision_tenant_keys(tenant)
    assert service.unwrap_deks(tenant, [key.wrapped]) == [key.plaintext]
    hmac = service.blind_index(tenant, [b"email\x1fexample"])
    service.rotate_kek(tenant)
    [(wrapped, version)] = service.rewrap(tenant, [key.wrapped])
    assert version == 2 and service.unwrap_deks(tenant, [wrapped]) == [key.plaintext]
    assert service.blind_index(tenant, [b"email\x1fexample"]) == hmac
    service.retire_kek_versions(tenant, 2)
    assert service.kek_versions(tenant) == (2, 2)
    with pytest.raises(KeyVersionRetired):
        service.unwrap_deks(tenant, [key.wrapped])
    with pytest.raises(ValueError):
        service.retire_kek_versions(tenant, 3)
    with pytest.raises(PiiIntegrityError):
        service.unwrap_deks(tenant, [wrapped[:-4] + "xxxx"])
    service.destroy_tenant_keys(tenant)
    with pytest.raises(KeyDestroyed):
        service.unwrap_deks(tenant, [wrapped])
    service.close()
    service.ping()


def test_key_hygiene(tenant):
    key = DataKey(b"x" * 32, "vault:v12:eA==")
    assert str(key) == repr(key) == "DataKey(<redacted>)" and key.kek_version == 12
    with pytest.raises(TypeError):
        pickle.dumps(key)
    with pytest.raises(PiiIntegrityError):
        DataKey(b"x", key.wrapped)
    for value in ("../sys", "tenant", "", tenant + "/rotate"):
        with pytest.raises(ValueError):
            key_names(value)
    for value in ("v1:x", "vault:v0:eA==", "vault:v1:", "vault:v1:bad$"):
        with pytest.raises(PiiIntegrityError):
            wrap_version(value)
    with pytest.raises(ValueError):
        InMemoryKeyService(production=True)
    with pytest.raises(ValueError):
        InMemoryKeyService(hmac_version=2)
    with pytest.raises(ValueError, match="memory key service"):
        Settings(app_env="production", key_service_backend="memory")


def test_envelope_roundtrip_nonces_and_integrity(tenant):
    key = b"k" * 32
    fields = {
        "table": "candidate_cases",
        "column": "email",
        "tenant_id": tenant,
        "row_id": str(uuid4()),
    }
    aad = associated_data(**fields)
    value = seal("Synthetic ü", key, aad=aad)
    assert open_value(value, key, aad=aad) == "Synthetic ü"
    assert len({seal("same", key, aad=aad)[3:15] for _ in range(10_000)}) == 10_000
    for field in fields:
        with pytest.raises(PiiIntegrityError):
            open_value(value, key, aad=associated_data(**(fields | {field: "different"})))
    for position in (3, 14, 15, len(value) - 1):
        tampered = bytearray(value)
        tampered[position] ^= 1
        with pytest.raises(PiiIntegrityError):
            open_value(bytes(tampered), key, aad=aad)
    for invalid in (b"v2:" + value[3:], value[:20], b"plaintext"):
        with pytest.raises(PiiIntegrityError):
            open_value(invalid, key, aad=aad)
    with pytest.raises(PiiIntegrityError):
        seal("x", b"short", aad=aad)
    with pytest.raises(PiiIntegrityError):
        open_value(value, b"short", aad=aad)
    assert associated_data(table="a|b", column="c", tenant_id="t", row_id="r") != associated_data(
        table="a", column="b|c", tenant_id="t", row_id="r"
    )


@pytest.mark.parametrize(
    ("raw", "email", "tokens"),
    [
        ("  TEST@Example.Com  ", "test@example.com", ("test@example.com",)),
        ("O’Brien O'Brien", "o’brien o'brien", ("brien", "o")),
        ("ＮＧＵＹＥＮ Van-An", "ｎｇｕｙｅｎ van-an", ("an", "nguyen", "van")),
        ("Straße STRASSE", "straße strasse", ("strasse",)),
        ("Nguyễn NGUYEN", "nguyễn nguyen", ("nguyen", "nguyễn")),
    ],
)
def test_golden_terms(raw, email, tokens):
    assert normalize_email(raw) == email
    assert name_tokens(raw) == tokens


def test_queries_and_domain_separation():
    assert parse_candidate_query(" X@EXAMPLE.test ") == EmailQuery("x@example.test")
    assert parse_candidate_query("Van An van") == NameQuery(("an", "van"))
    assert mask_email("hi@example.test") == "h***@example.test"
    assert email_input(" EXAMPLE ") == b"email\x1fexample"
    assert name_input("example") == b"name\x1fexample"
    for value in ("", "a", "--", "x" * 101, "a\x00b"):
        with pytest.raises(EmptyCandidateQuery):
            parse_candidate_query(value)


def test_tenant_failure_is_atomic_and_non_pii_routes_stay_available():
    app = create_app("sqlite://")

    def down(*args):
        raise KeyServiceUnavailable() from None

    app.state.key_service.provision_tenant_keys = down
    app.state.key_service.ping = down
    with TestClient(app) as client:
        response = client.post(
            "/v1/tenants", json={"name": "Synthetic", "slug": "synthetic", "admin_id": "admin"}
        )
        assert response.status_code == 503 and response.headers["retry-after"] == "5"
        assert response.json()["type"].endswith("#key-service-unavailable")
        assert client.get("/health/ready").json()["checks"]["key_service"] == "down"
        assert client.get("/health/live").status_code == 200
        with app.state.session_factory() as session:
            assert session.scalar(select(func.count()).select_from(Tenant)) == 0


def adapter(handler, **kwargs):
    return OpenBaoKeyService(
        address="http://bao.test",
        token="synthetic-token",
        transport=httpx.MockTransport(handler),
        **kwargs,
    )


@pytest.mark.parametrize(
    ("status", "error"),
    [
        (403, KeyAccessDenied),
        (404, KeyDestroyed),
        (503, KeyServiceUnavailable),
        (400, PiiIntegrityError),
        (401, KeyServiceUnavailable),
        (429, KeyServiceUnavailable),
    ],
)
def test_adapter_errors_are_static(status, error, tenant):
    service = adapter(lambda r: httpx.Response(status, text="SECRET-response"))
    with pytest.raises(error) as result:
        service.generate_dek(tenant)
    assert "SECRET" not in str(result.value) and result.value.__cause__ is None
    assert result.value.__suppress_context__
    service.close()


def test_adapter_request_timeout_and_bad_payloads(tenant):
    missing = adapter(lambda r: httpx.Response(400, text="encryption key not found"))
    with pytest.raises(KeyDestroyed):
        missing.unwrap_deks(tenant, ["vault:v1:eA=="])

    def timeout(request):
        raise httpx.ReadTimeout("SECRET", request=request)

    service = adapter(timeout)
    with pytest.raises(KeyServiceUnavailable):
        service.generate_dek(tenant)
    assert service.unwrap_deks(tenant, []) == []
    for data in (
        {},
        {"data": {"plaintext": "bad", "ciphertext": "vault:v1:eA=="}},
        {"data": {"batch_results": [{"error": "SECRET"}]}},
    ):
        service = adapter(lambda r, data=data: httpx.Response(200, json=data))
        with pytest.raises(PiiIntegrityError):
            service.generate_dek(tenant)
        with pytest.raises(PiiIntegrityError):
            service.unwrap_deks(tenant, ["vault:v1:eA=="])
    service = adapter(lambda r: httpx.Response(200, text="not-json"))
    with pytest.raises(KeyServiceUnavailable):
        service.generate_dek(tenant)
    service = adapter(lambda r: httpx.Response(400, text="minimum decryption version"))
    with pytest.raises(KeyVersionRetired):
        service.generate_dek(tenant)


def test_adapter_contract_auth_and_observability(tenant, monkeypatch, caplog):
    requests = []
    raw_key = b"s" * 32
    wrapped = "vault:v2:c2VjcmV0"
    exporter = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(exporter))
    monkeypatch.setattr(openbao, "tracer", provider.get_tracer("test"))

    def handler(request):
        body = json.loads(request.content or b"{}")
        requests.append((request.url.path, body))
        path = request.url.path
        if path.endswith("/login") or path.endswith("/renew-self"):
            return httpx.Response(
                200, json={"auth": {"client_token": "private-token", "lease_duration": 60}}
            )
        assert request.headers["X-Vault-Token"] == "private-token"
        if "/datakey/" in path:
            data = {"plaintext": base64.b64encode(raw_key).decode(), "ciphertext": wrapped}
        elif "/decrypt/" in path:
            data = {"batch_results": [{"plaintext": base64.b64encode(raw_key).decode()}]}
        elif "/rewrap/" in path:
            data = {"batch_results": [{"ciphertext": wrapped}]}
        elif "/hmac/" in path:
            assert body["key_version"] == 3
            assert body["batch_input"][0]["key_version"] == 3
            data = {
                "batch_results": [
                    {"hmac": "vault:v3:" + base64.b64encode(bytes.fromhex("ab" * 32)).decode()}
                ]
            }
        elif request.method == "GET":
            data = {"latest_version": 2, "min_decryption_version": 1}
        else:
            return httpx.Response(204)
        return httpx.Response(200, json={"data": data})

    service = OpenBaoKeyService(
        address="http://bao.test",
        role_id="role",
        secret_id="secret",
        hmac_version=3,
        transport=httpx.MockTransport(handler),
    )
    key = service.generate_dek(tenant)
    assert key.plaintext == raw_key
    assert service.unwrap_deks(tenant, [wrapped]) == [raw_key]
    assert service.rewrap(tenant, [wrapped]) == [(wrapped, 2)]
    assert service.blind_index(tenant, [b"email\x1fprivate"]) == [bytes.fromhex("ab" * 32)]
    assert service.kek_versions(tenant) == (2, 1)
    service.provision_tenant_keys(tenant)
    service.rotate_kek(tenant)
    service.retire_kek_versions(tenant, 2)
    service._refresh_at = 0
    service.generate_dek(tenant)
    assert sum(path.endswith("/login") for path, _ in requests) == 1
    assert sum(path.endswith("/renew-self") for path, _ in requests) == 1
    service._refresh_at = service._expires_at = 0
    service.generate_dek(tenant)
    assert sum(path.endswith("/login") for path, _ in requests) == 2
    spans = exporter.get_finished_spans()
    assert spans and all(
        set(span.attributes) <= {"operation", "tenant_id", "key_version", "batch_size", "outcome"}
        for span in spans
    )
    captured = caplog.text + repr([dict(span.attributes) for span in spans])
    for secret in (
        base64.b64encode(raw_key).decode(),
        wrapped,
        "private-token",
        "email\x1fprivate",
        "ab" * 32,
        base64.b64encode(bytes.fromhex("ab" * 32)).decode(),
    ):
        assert secret not in captured
    service.close()


def test_worker_probe_reports_key_service_degradation():
    from app.shared.worker_runtime import WorkerProbeServer, WorkerStatus

    def down():
        raise KeyServiceUnavailable() from None

    probe = WorkerProbeServer(
        WorkerStatus(ready=True), host="127.0.0.1", port=0, key_service_check=down
    )
    probe.start()
    try:
        with httpx.Client() as client:
            response = client.get(f"http://127.0.0.1:{probe._server.server_port}/health/ready")
        assert response.status_code == 200
        assert response.json() == {"status": "degraded", "checks": {"key_service": "down"}}
    finally:
        probe.close()


def test_ping_caches_up_and_down_without_authenticating():
    calls = []
    healthy = False

    def handler(request):
        assert request.url.path == "/v1/sys/health"
        assert "X-Vault-Token" not in request.headers
        calls.append(request.url.path)
        return httpx.Response(200 if healthy else 503, json={})

    service = adapter(handler)
    for _ in range(2):
        with pytest.raises(KeyServiceUnavailable):
            service.ping()
    assert len(calls) == 1 and openbao.UP._value.get() == 0
    healthy = True
    service._probe_at = 0
    service.ping()
    service.ping()
    assert len(calls) == 2 and openbao.UP._value.get() == 1
    service.close()


def test_factory_scopes_credentials_and_sanitizes_files(monkeypatch, tmp_path):
    from app.shared.crypto.factory import build_key_service, provision_new_tenant

    path = tmp_path / "role"
    path.write_text("synthetic-provision-role")
    monkeypatch.setenv("OPENBAO_ROLE_ID", "runtime-role")
    monkeypatch.setenv("OPENBAO_SECRET_ID", "runtime-secret")
    monkeypatch.setenv("OPENBAO_PROVISION_ROLE_ID_FILE", str(path))
    monkeypatch.setenv("OPENBAO_PROVISION_SECRET_ID", "provision-secret")
    settings = Settings(key_service_backend="openbao")
    normal = build_key_service(settings)
    provision = build_key_service(settings, provision=True)
    assert normal._role_id == "runtime-role" and provision._role_id == "synthetic-provision-role"
    normal.close()
    provision.close()
    path.unlink()
    with pytest.raises(KeyServiceUnavailable):
        build_key_service(settings, provision=True)
    fake = build_key_service(Settings(key_service_backend="memory"))
    tenant = str(uuid4())
    provision_new_tenant(Settings(key_service_backend="memory"), fake, tenant)
    assert fake.generate_dek(tenant).kek_version == 1


def test_provision_cli_selects_only_existing_tenants(monkeypatch, tmp_path):
    from app.shared.database import Base, DatabaseRole, build_session_factory
    from app.workers import pii_keys

    settings = Settings(database_url=f"sqlite:///{tmp_path}/tenants.db")
    sessions = build_session_factory(settings.database_url, role=DatabaseRole.APP)
    Base.metadata.create_all(sessions.kw["bind"])
    tenant = str(uuid4())
    with sessions() as session:
        session.add(Tenant(id=tenant, name="Synthetic", slug="synthetic"))
        session.commit()
    called = []

    class Service:
        def provision_tenant_keys(self, tenant_id):
            called.append(tenant_id)

        def close(self):
            pass

    monkeypatch.setattr(pii_keys, "Settings", lambda: settings)
    monkeypatch.setattr(pii_keys, "build_key_service", lambda *a, **k: Service())
    monkeypatch.setattr("sys.argv", ["pii_keys", "provision", "--all"])
    pii_keys.main()
    assert called == [tenant]
    monkeypatch.setattr("sys.argv", ["pii_keys", "provision", "--tenant", str(uuid4())])
    with pytest.raises(SystemExit):
        pii_keys.main()
    assert called == [tenant]
    sessions.kw["bind"].dispose()


@pytest.mark.parametrize(
    "configuration",
    [
        {"mount": "../sys"},
        {"hmac_version": 0},
        {"timeout": 0},
        {"timeout": 3},
        {"token": "synthetic-token", "role_id": "role", "secret_id": "secret"},
    ],
)
def test_adapter_rejects_invalid_configuration_before_connecting(configuration):
    with pytest.raises(ValueError):
        OpenBaoKeyService(address="http://bao.test", **configuration)


def test_authentication_renews_or_relogs_before_accessing_keys(tenant):
    paths = []

    def handler(request):
        paths.append(request.url.path)
        if request.url.path.endswith("renew-self"):
            assert request.headers["X-Vault-Token"] == "old-token"
            return httpx.Response(403)
        if request.url.path.endswith("login"):
            return httpx.Response(
                200, json={"auth": {"client_token": "replacement-token", "lease_duration": 60}}
            )
        assert request.headers["X-Vault-Token"] == "replacement-token"
        return httpx.Response(
            200,
            json={
                "data": {
                    "plaintext": base64.b64encode(b"k" * 32).decode(),
                    "ciphertext": "vault:v1:eA==",
                }
            },
        )

    service = OpenBaoKeyService(
        address="http://bao.test",
        role_id="role",
        secret_id="secret",
        transport=httpx.MockTransport(handler),
    )
    service._token, service._expires_at = "old-token", float("inf")
    try:
        assert service.generate_dek(tenant).plaintext == b"k" * 32
        assert paths[:2] == ["/v1/auth/token/renew-self", "/v1/auth/approle/login"]
        assert len(paths) == 3
    finally:
        service.close()


@pytest.mark.parametrize(
    "auth",
    [
        {},
        {"lease_duration": 0},
        {"lease_duration": 3601},
        {"lease_duration": "invalid"},
        {"lease_duration": 60},
    ],
)
def test_invalid_login_response_fails_closed_without_a_key_request(tenant, auth):
    requests = []

    def handler(request):
        requests.append(request.url.path)
        return httpx.Response(200, json={"auth": auth})

    service = OpenBaoKeyService(
        address="http://bao.test",
        role_id="role",
        secret_id="secret",
        transport=httpx.MockTransport(handler),
    )
    try:
        with pytest.raises(KeyServiceUnavailable) as error:
            service.generate_dek(tenant)
        assert error.value.__cause__ is None and error.value.__suppress_context__
        assert requests == ["/v1/auth/approle/login"]
    finally:
        service.close()


def test_missing_authentication_never_sends_a_key_request(tenant):
    def unexpected(request):
        pytest.fail("Key request sent without credentials")

    service = OpenBaoKeyService(
        address="http://bao.test", transport=httpx.MockTransport(unexpected)
    )
    try:
        with pytest.raises(KeyServiceUnavailable):
            service.generate_dek(tenant)
    finally:
        service.close()


@pytest.mark.parametrize(
    "operation,data",
    [
        ("rewrap", {"batch_results": [{}]}),
        ("blind_index", {"batch_results": [{"hmac": "other:v1:eA=="}]}),
        ("blind_index", {"batch_results": [{"hmac": "vault:v2:eA=="}]}),
        ("blind_index", {"batch_results": [{}]}),
        ("blind_index", {"batch_results": [{"hmac": "vault:v1:eA=="}]}),
        ("kek_versions", {}),
        ("kek_versions", {"latest_version": "invalid", "min_decryption_version": 1}),
    ],
)
def test_malformed_key_responses_never_return_partial_results(tenant, operation, data):
    service = adapter(lambda request: httpx.Response(200, json={"data": data}))
    try:
        args = (
            []
            if operation == "kek_versions"
            else [[b"name\x1fsynthetic"] if operation == "blind_index" else ["vault:v1:eA=="]]
        )
        with pytest.raises(PiiIntegrityError) as error:
            getattr(service, operation)(tenant, *args)
        assert error.value.__cause__ is None and error.value.__suppress_context__
    finally:
        service.close()


@pytest.mark.parametrize("delete_effective", [True, False])
def test_destroy_requires_confirmed_absence_of_both_keys(tenant, delete_effective):
    remaining = set(key_names(tenant))

    def handler(request):
        name = request.url.path.split("/")[4]
        if request.method == "POST":
            assert request.url.path.endswith("/config")
            assert json.loads(request.content) == {"deletion_allowed": True}
            return httpx.Response(204)
        if request.method == "DELETE":
            if delete_effective:
                remaining.remove(name)
            return httpx.Response(204)
        return httpx.Response(200, json={"data": {}}) if name in remaining else httpx.Response(404)

    service = adapter(handler)
    try:
        if delete_effective:
            service.destroy_tenant_keys(tenant)
            assert not remaining
        else:
            with pytest.raises(KeyServiceUnavailable):
                service.destroy_tenant_keys(tenant)
            assert remaining == set(key_names(tenant))
        with pytest.raises(ValueError):
            service.retire_kek_versions(tenant, 0)
    finally:
        service.close()


@pytest.mark.parametrize("failure", [None, KeyDestroyed, PiiIntegrityError, KeyServiceUnavailable])
def test_provision_path_always_closes_privileged_client(tenant, monkeypatch, failure):
    from app.shared.crypto import factory

    calls = []

    class Provision:
        def provision_tenant_keys(self, tenant_id):
            calls.append(tenant_id)
            if failure:
                raise failure() from None

        def close(self):
            calls.append("closed")

    def build(settings, *, provision):
        assert provision
        return Provision()

    monkeypatch.setattr(factory, "build_key_service", build)
    if failure:
        with pytest.raises(KeyServiceUnavailable):
            factory.provision_new_tenant(Settings(key_service_backend="openbao"), None, tenant)
    else:
        factory.provision_new_tenant(Settings(key_service_backend="openbao"), None, tenant)
    assert calls == [tenant, "closed"]


def test_worker_probes_keep_liveness_metrics_and_dependency_status_distinct():
    from app.shared.worker_runtime import WorkerProbeServer, WorkerStatus

    state = WorkerStatus(ready=True)
    probe = WorkerProbeServer(state, host="127.0.0.1", port=0, key_service_check=lambda: None)
    probe.start()
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{probe._server.server_port}") as client:
            assert client.get("/health/live").status_code == 200
            assert client.get("/health/ready").json() == {
                "status": "ok",
                "checks": {"key_service": "up"},
            }
            metrics = client.get("/metrics")
            assert metrics.status_code == 200 and "talentflow_key_service_up" in metrics.text
            assert client.get("/unmapped").status_code == 404
            state.ready = False
            assert client.get("/health/ready").status_code == 503
            assert client.get("/health/live").status_code == 200
            state.live = False
            assert client.get("/health/live").status_code == 503
    finally:
        probe.close()
