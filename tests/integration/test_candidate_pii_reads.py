"""Ciphertext read cutover: authorization, blind indexes, purge and replay."""

from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.main import create_app
from app.modules.candidates.persistence import CandidateCase, CandidateDataKey
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.identity.security import ROLE_PERMISSIONS
from app.modules.organization.persistence import Membership, User
from app.shared.crypto.ports import KeyDestroyed, KeyServiceUnavailable
from app.shared.idempotency import IdempotencyRecord
from tests.integration.test_candidate_pii_writes import payload
from tests.integration.test_candidate_pii_writes import staff as staff_fixture

staff = staff_fixture


@pytest.fixture
def created(staff):
    app, client, tenant, headers, job = staff
    body = payload(job) | dict(first_name="Nguyen Van", last_name="An", email="an.nguyen@acme.test")
    response = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
    )
    assert response.status_code == 201, response.text
    return app, client, tenant, headers, body, response.json()["id"]


def member(app, tenant, role):
    with app.state.session_factory.begin() as s:
        s.add(User(id=role))
        s.flush()
        s.add(Membership(tenant_id=tenant["id"], user_id=role, role=role))


@pytest.mark.parametrize(
    "role,allowed,full",
    [
        ("tenant_admin", True, True),
        ("recruiter", True, True),
        ("hiring_manager", True, False),
        ("auditor", True, False),
        ("interviewer", False, False),
    ],
)
def test_candidate_route_role_matrix(created, role, allowed, full):
    app, client, tenant, headers, body, case_id = created
    member(app, tenant, role)
    actor = headers | {"X-Actor-Id": role}
    for url in ("/v1/candidate-cases", f"/v1/candidate-cases/{case_id}"):
        result = client.get(url, headers=actor)
        assert result.status_code == (200 if allowed else 403), result.text
        if allowed:
            value = result.json()["items"][0] if "items" in result.json() else result.json()
            assert value["email"] == (body["email"] if full else "a***@acme.test")
            assert value["first_name"] == "Nguyen Van"
            assert not any(k.endswith(("_enc", "_bidx")) for k in value)
    result = client.post(
        "/v1/candidate-cases", headers=actor, json=body | {"email": f"{role}@acme.test"}
    )
    assert result.status_code == (201 if full else 403)
    result = client.patch(
        f"/v1/candidate-cases/{case_id}/stage",
        headers=actor,
        json={"target_stage": "screening", "expected_version": 1},
    )
    assert result.status_code == (200 if full else 403)
    if full:
        assert result.json()["email"] == body["email"]


def test_openapi_candidate_route_inventory():
    """Fail when a candidate-bearing response is added without a matrix entry."""
    schema = create_app("sqlite://").openapi()
    definitions = schema["components"]["schemas"]

    def candidate(value, seen=frozenset()):
        if not isinstance(value, dict):
            return False
        if "$ref" in value:
            name = value["$ref"].rsplit("/", 1)[1]
            return name not in seen and candidate(definitions[name], seen | {name})
        fields = value.get("properties", {})
        return (
            {"first_name", "email"} <= fields.keys()
            or "candidate_name" in fields
            or any(candidate(v, seen) for v in value.values() if isinstance(v, dict))
            or any(
                candidate(v, seen)
                for values in value.values()
                if isinstance(values, list)
                for v in values
            )
        )

    inventory = {
        (method, path)
        for path, methods in schema["paths"].items()
        for method, operation in methods.items()
        if method in {"get", "post", "patch", "put", "delete"}
        if any(
            candidate(r.get("content", {}).get("application/json", {}).get("schema", {}))
            for code, r in operation.get("responses", {}).items()
            if code.startswith("2")
        )
    }
    assert inventory == {
        ("get", "/v1/candidate-cases"),
        # Search has its own matrix in test_candidate_search_api.py.
        ("get", "/v1/candidate-search"),
        ("post", "/v1/candidate-cases"),
        ("get", "/v1/candidate-cases/{candidate_case_id}"),
        ("patch", "/v1/candidate-cases/{candidate_case_id}/stage"),
        ("get", "/v1/interviews"),
    }


@pytest.mark.parametrize(
    "query,match",
    [
        ("Nguyen", True),
        ("nguyen van", True),
        ("An Nguyen", True),
        ("an.nguyen@acme.test", True),
        ("nguy", False),
        ("Nguyen Binh", False),
        ("acme.test", False),
        ("ＮＧＵＹＥＮ", True),
        ("Nguyen-nguyen An", True),
    ],
)
def test_search_spec_examples(created, query, match):
    _, client, _, headers, _, case_id = created
    response = client.get("/v1/candidate-cases", headers=headers, params={"q": query})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == int(match)
    assert [item["id"] for item in response.json()["items"]] == ([case_id] if match else [])


def test_email_query_does_not_bypass_masking(created):
    app, client, tenant, headers, body, _ = created
    member(app, tenant, "hiring_manager")
    actor = headers | {"X-Actor-Id": "hiring_manager"}
    assert (
        client.get("/v1/candidate-cases", headers=actor, params={"q": body["email"]}).status_code
        == 403
    )
    assert (
        client.get("/v1/candidate-cases", headers=actor, params={"q": "Nguyen"}).status_code == 200
    )


def test_replay_uses_ciphertext_and_current_permission(created, monkeypatch):
    app, client, _, headers, body, case_id = created
    with app.state.session_factory.begin() as s:
        assert not {"first_name", "last_name", "email"} & set(CandidateCase.__mapper__.attrs.keys())
        replay = s.scalar(select(IdempotencyRecord))
        replay.body = {"email": "not the source"}
    monkeypatch.setitem(
        ROLE_PERMISSIONS, "tenant_admin", ROLE_PERMISSIONS["tenant_admin"] - {"candidate:pii:read"}
    )
    replay = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
    )
    assert replay.status_code == 201, replay.text
    assert replay.json()["email"] == "a***@acme.test"
    assert replay.headers["Idempotent-Replayed"] == "true"
    detail = client.get(f"/v1/candidate-cases/{case_id}", headers=headers).json()
    assert detail["first_name"] == "Nguyen Van" and detail["email"] == "a***@acme.test"
    monkeypatch.setitem(ROLE_PERMISSIONS, "tenant_admin", frozenset())
    assert (
        client.post(
            "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
        ).status_code
        == 403
    )


def test_batch_cache_cleared_on_uow_end(created, monkeypatch):
    app, _, tenant, _, _, case_id = created
    original = app.state.key_service.unwrap_deks
    unwrap = Mock(wraps=original)
    monkeypatch.setattr(app.state.key_service, "unwrap_deks", unwrap)
    for end in ("commit", "rollback", "close"):
        s = app.state.session_factory(info={"key_service": app.state.key_service})
        row = s.get(CandidateCase, case_id)
        vault = CandidatePiiVault(s)
        vault.open_cases(tenant["id"], [row])
        vault.open_cases(tenant["id"], [row])
        raw = s.info["pii_deks"][(tenant["id"], case_id)]
        getattr(s, end)()
        assert "pii_deks" not in s.info
        assert not any(raw)
        s.close()
    assert unwrap.call_count == 3


@pytest.mark.parametrize("failure", ["key", "tag", "null"])
def test_live_corruption_fails_closed(created, failure):
    app, client, _, headers, _, case_id = created
    if failure == "null":
        # Simulate damaged storage in this disposable SQLite DB. M2 rejects
        # ordinary NULL writes; the reader must still fail closed if corruption
        # exists beneath the constraint. Restore checking on the same connection.
        with app.state.session_factory.kw["bind"].begin() as c:
            c.exec_driver_sql("PRAGMA ignore_check_constraints=ON")
            try:
                c.execute(
                    update(CandidateCase).where(CandidateCase.id == case_id).values(email_enc=None)
                )
            finally:
                c.exec_driver_sql("PRAGMA ignore_check_constraints=OFF")
    with app.state.session_factory.begin() as s:
        row = s.get(CandidateCase, case_id)
        if failure == "key":
            s.delete(s.get(CandidateDataKey, case_id))
        elif failure == "tag":
            row.email_enc = row.email_enc[:-1] + bytes([row.email_enc[-1] ^ 1])
    with TestClient(app, raise_server_exceptions=False) as safe:
        response = safe.get(f"/v1/candidate-cases/{case_id}", headers=headers)
    assert response.status_code == 500
    assert "an.nguyen" not in response.text


def test_outage_fails_closed_and_recovers(created, monkeypatch):
    app, client, _, headers, body, case_id = created

    def down(*args, **kwargs):
        raise KeyServiceUnavailable() from None

    with monkeypatch.context() as m:
        m.setattr(app.state.key_service, "unwrap_deks", down)
        m.setattr(app.state.key_service, "blind_index", down)
        for method, url, kwargs in [
            ("get", f"/v1/candidate-cases/{case_id}", {}),
            ("get", "/v1/candidate-cases", {}),
            ("get", "/v1/candidate-cases", {"params": {"q": "Nguyen"}}),
            ("post", "/v1/candidate-cases", {"json": body | {"email": "new@test.invalid"}}),
        ]:
            response = getattr(client, method)(url, headers=headers, **kwargs)
            assert response.status_code == 503, response.text
            assert response.json()["type"].endswith("#key-service-unavailable")
            assert response.headers["Retry-After"] == "5"
        assert client.get("/v1/requisitions", headers=headers).status_code == 200
    assert client.get(f"/v1/candidate-cases/{case_id}", headers=headers).status_code == 200


def test_crypto_shred_live_lookup_replay_search_and_reapply(created, monkeypatch):
    app, client, tenant, headers, body, case_id = created
    with app.state.session_factory.begin() as s:
        row = s.get(CandidateCase, case_id)
        old_ciphertext, old_index = row.email_enc, row.email_bidx
        row.stage = "rejected"
        row.terminal_at = datetime.now(UTC) - timedelta(days=31)
    assert (
        client.put("/v1/retention-policy", headers=headers, json={"retention_days": 30}).status_code
        == 200
    )

    def forbidden(*args, **kwargs):
        raise AssertionError("purge must not call OpenBao")

    with monkeypatch.context() as m:
        m.setattr(app.state.key_service, "unwrap_deks", forbidden)
        m.setattr(app.state.key_service, "blind_index", forbidden)
        response = client.post("/v1/retention/purge", headers=headers)
        assert response.status_code == 200, response.text
        assert response.json()["purged_count"] == 1
        assert (
            client.get(f"/v1/candidate-cases/{case_id}", headers=headers).json()["first_name"]
            == "Redacted"
        )
    with app.state.session_factory() as s:
        row = s.get(CandidateCase, case_id)
        assert row.email_enc is row.email_bidx is None
        assert row.name_tokens_bidx == [] and s.get(CandidateDataKey, case_id) is None
        tombstone = s.scalar(select(IdempotencyRecord))
        assert tombstone.state == "shredded" and tombstone.fingerprint == ""
        assert tombstone.body is tombstone.headers is tombstone.body_enc is None
        with pytest.raises(KeyDestroyed):
            CandidatePiiVault(s, app.state.key_service)._key(row)
        assert old_ciphertext and old_index
    for query in (body["email"], "Nguyen"):
        assert (
            client.get("/v1/candidate-cases", headers=headers, params={"q": query}).json()["total"]
            == 0
        )
    replay = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
    )
    assert replay.status_code == 404 and replay.json()["type"].endswith(
        "#idempotency-result-purged"
    )
    changed = client.post(
        "/v1/candidate-cases",
        headers=headers | {"Idempotency-Key": "create"},
        json=body | {"email": "other@acme.test"},
    )
    assert changed.status_code == 404
    new = client.post("/v1/candidate-cases", headers=headers, json=body)
    assert new.status_code == 201 and new.json()["id"] != case_id


def test_foreign_tenant_and_unauthenticated_route_inventory(created):
    from tests.integration.test_tenant_rbac import bootstrap_tenant

    _, client, _, _, body, case_id = created
    foreign = bootstrap_tenant(client, "foreign-reader", "other")
    headers = {"X-Tenant-Id": foreign["id"], "X-Actor-Id": "other"}
    assert client.get("/v1/candidate-cases", headers=headers).json()["items"] == []
    for method, url, kwargs in [
        ("get", f"/v1/candidate-cases/{case_id}", {}),
        ("post", "/v1/candidate-cases", {"json": body}),
        (
            "patch",
            f"/v1/candidate-cases/{case_id}/stage",
            {"json": {"target_stage": "screening", "expected_version": 1}},
        ),
    ]:
        response = getattr(client, method)(url, headers=headers, **kwargs)
        assert response.status_code == 404
        assert "Nguyen" not in response.text
    for method, url, kwargs in [
        ("get", "/v1/candidate-cases", {}),
        ("get", "/v1/candidate-search", {}),
        ("get", f"/v1/candidate-cases/{case_id}", {}),
        ("post", "/v1/candidate-cases", {"json": body}),
        (
            "patch",
            f"/v1/candidate-cases/{case_id}/stage",
            {"json": {"target_stage": "screening", "expected_version": 1}},
        ),
        ("get", "/v1/interviews", {}),
    ]:
        assert getattr(client, method)(url, **kwargs).status_code == 403


@pytest.mark.parametrize(
    "role,allowed",
    [
        ("tenant_admin", True),
        ("recruiter", True),
        ("interviewer", True),
        ("hiring_manager", False),
        ("auditor", False),
    ],
)
def test_interview_route_role_matrix(created, role, allowed):
    app, client, tenant, headers, _, case_id = created
    member(app, tenant, "interviewer")
    if role != "interviewer":
        member(app, tenant, role)
    result = client.post(
        f"/v1/candidate-cases/{case_id}/interviews",
        headers=headers,
        json={
            "interviewer_id": "interviewer",
            "scheduled_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        },
    )
    assert result.status_code == 201, result.text
    with app.state.session_factory.begin():
        assert not {"first_name", "last_name", "email"} & set(CandidateCase.__mapper__.attrs.keys())
    response = client.get(
        "/v1/interviews",
        headers=headers | {"X-Actor-Id": role},
        params={"interviewer": "me"} if role == "interviewer" else {},
    )
    assert response.status_code == (200 if allowed else 403), response.text
    if allowed:
        assert response.json()["items"][0]["candidate_name"] == "Nguyen Van An"
        assert "_enc" not in response.text


def test_notification_outage_defers_lease_without_exhausting_attempts(created):
    from app.modules.notifications.application.delivery_worker import DeliveryWorker
    from app.modules.notifications.persistence import NotificationDelivery

    app, _, tenant, headers, _, _ = created
    with app.state.session_factory.begin() as s:
        s.add(
            NotificationDelivery(
                tenant_id=tenant["id"], recipient_id=headers["X-Actor-Id"], payload_json={}
            )
        )

    def down(_):
        raise KeyServiceUnavailable() from None

    worker = DeliveryWorker(app.state.session_factory, sender=down, max_attempts=1)
    assert worker.deliver_pending() == 0
    assert worker.deliver_pending() == 0
    with app.state.session_factory.begin() as s:
        delivery = s.scalar(select(NotificationDelivery))
        assert delivery.status == "processing" and delivery.attempts == 0
        assert delivery.last_error == "Key service is unavailable"
        delivery.lease_expires_at = datetime.now(UTC) - timedelta(seconds=1)
    worker.sender = lambda _: None
    assert worker.deliver_pending() == 1


def test_search_boundary_lengths(created):
    _, client, _, headers, _, _ = created
    for q in ("An", "x" * 100):
        assert (
            client.get("/v1/candidate-cases", headers=headers, params={"q": q}).status_code == 200
        )


def test_replay_newly_granted_pii_permission_uses_canonical_email(created, monkeypatch):
    app, client, _, headers, body, _ = created
    full = ROLE_PERMISSIONS["tenant_admin"]
    monkeypatch.setitem(ROLE_PERMISSIONS, "tenant_admin", full - {"candidate:pii:read"})
    body = body | {"email": "second@acme.test"}
    keyed = headers | {"Idempotency-Key": "initially-masked"}
    result = client.post("/v1/candidate-cases", headers=keyed, json=body)
    assert result.status_code == 201 and result.json()["email"] == "s***@acme.test"
    monkeypatch.setitem(ROLE_PERMISSIONS, "tenant_admin", full)
    assert (
        client.post("/v1/candidate-cases", headers=keyed, json=body).json()["email"]
        == body["email"]
    )


def test_careers_reapply_gets_new_key_and_consent_after_purge(tmp_path):
    from app.modules.candidates.persistence import CandidateConsent
    from app.shared.settings import Settings
    from tests.integration.test_public_careers import apply
    from tests.integration.test_tenant_rbac import bootstrap_tenant

    app = create_app(
        "sqlite://",
        Settings(app_env="test", attachment_storage_root=str(tmp_path), rate_limit_enabled=False),
    )
    with TestClient(app) as client:
        tenant = bootstrap_tenant(client, "reapply", "admin")
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": "admin"}
        job = client.post(
            "/v1/requisitions", headers=headers, json={"title": "Engineer", "department": "IT"}
        ).json()
        assert (
            client.patch(
                f"/v1/requisitions/{job['id']}/publication",
                headers=headers,
                json={"published": True},
            ).status_code
            == 200
        )
        context = app, client, tenant, headers, job, tmp_path
        first = apply(context)
        assert first.status_code == 202
        with app.state.session_factory.begin() as s:
            row = s.scalar(select(CandidateCase))
            first_id = row.id
            row.stage = "rejected"
            row.terminal_at = datetime.now(UTC) - timedelta(days=31)
            old_wrap = s.get(CandidateDataKey, first_id).wrapped_dek
        client.put("/v1/retention-policy", headers=headers, json={"retention_days": 30})
        assert client.post("/v1/retention/purge", headers=headers).json()["purged_count"] == 1
        assert apply(context, {"email": " AVERY@EXAMPLE.TEST "}).status_code == 202
        with app.state.session_factory() as s:
            live = s.scalar(select(CandidateCase).where(CandidateCase.anonymized_at.is_(None)))
            assert live.id != first_id
            assert s.get(CandidateDataKey, live.id).wrapped_dek != old_wrap
            assert s.get(CandidateConsent, first_id).text_enc is None
            s.info["key_service"] = app.state.key_service
            consent = s.get(CandidateConsent, live.id)
            assert (
                CandidatePiiVault(s).open_consent(live, consent)
                == client.get(f"/v1/public/tenants/{tenant['slug']}/consent").json()["text"]
            )


def test_guard_checks_both_verified_request_and_bound_session(created):
    from types import SimpleNamespace

    from app.shared.crypto.ports import PiiIntegrityError

    app, _, tenant, _, _, _ = created
    with app.state.session_factory() as s:
        s.info["event_request"] = SimpleNamespace(state=SimpleNamespace(tenant_id=tenant["id"]))
        s.info["tenant_id"] = "foreign"
        with pytest.raises(PiiIntegrityError):
            CandidatePiiVault(s, app.state.key_service).email_index(
                tenant["id"], "unused@example.test"
            )


def test_unbackfilled_legacy_replay_never_falls_back_to_plaintext(created):
    app, _, _, headers, body, _ = created
    with app.state.session_factory.begin() as s:
        row = s.scalar(select(IdempotencyRecord))
        row.subject_id = None
        row.body_enc = None
        row.body = body  # Explicitly seed the pre-encryption replay format.
    with TestClient(app, raise_server_exceptions=False) as client:
        result = client.post(
            "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
        )
        assert result.status_code == 500
        assert body["email"] not in result.text


def test_live_replay_missing_tenant_key_is_integrity_failure(created, monkeypatch, caplog):
    app, _, _, headers, body, _ = created

    def missing(*args):
        raise KeyDestroyed() from None

    monkeypatch.setattr(app.state.key_service, "unwrap_deks", missing)
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.post(
            "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
        )
    assert response.status_code == 500, response.text
    assert response.json()["type"].endswith("#internal-error")
    assert body["email"] not in response.text
    assert "pii.live_key_missing" in caplog.text


@pytest.mark.parametrize("subject", ["missing", "anonymized"])
def test_replay_unavailable_subject_is_purged_without_key_call(created, monkeypatch, subject):
    app, _, _, headers, body, case_id = created
    with app.state.session_factory.begin() as session:
        row = session.get(CandidateCase, case_id)
        if subject == "missing":
            session.delete(row)
        else:
            row.anonymized_at = datetime.now(UTC)
        # Keep the record completed to exercise replay racing a purge, rather
        # than the earlier tombstone check.
    unwrap = Mock(side_effect=AssertionError("purged replay must not unwrap"))
    monkeypatch.setattr(app.state.key_service, "unwrap_deks", unwrap)
    with TestClient(app) as client:
        result = client.post(
            "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "create"}, json=body
        )
    assert result.status_code == 404
    assert result.json()["type"].endswith("#idempotency-result-purged")
    unwrap.assert_not_called()
