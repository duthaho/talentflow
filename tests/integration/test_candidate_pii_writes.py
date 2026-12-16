"""Expand release keeps reads identical while commands atomically dual-write."""

import pytest
from fastapi import Response
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.idempotency import _complete
from app.main import create_app
from app.modules.candidates.application.consent import render_consent
from app.modules.candidates.infrastructure.pii_vault import CandidatePiiVault
from app.modules.candidates.persistence import CandidateCase, CandidateConsent, CandidateDataKey
from app.shared.crypto.envelope import associated_data, open_value
from app.shared.crypto.ports import KeyServiceUnavailable, PiiIntegrityError
from app.shared.idempotency import IdempotencyRecord
from app.shared.models import AuditEvent, OutboxEvent
from app.shared.settings import Settings
from tests.integration.test_public_careers import apply
from tests.integration.test_tenant_rbac import bootstrap_tenant


@pytest.fixture
def staff():
    app = create_app("sqlite://", Settings(app_env="test", rate_limit_enabled=False))
    with TestClient(app) as client:
        tenant = bootstrap_tenant(client, "pii-writes", "staff")
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": "staff"}
        job = client.post(
            "/v1/requisitions", headers=headers, json={"title": "Engineer", "department": "Test"}
        ).json()
        yield app, client, tenant, headers, job


def payload(job):
    return dict(
        requisition_id=job["id"],
        first_name="Synthetic",
        last_name="Candidate",
        email="synthetic@example.test",
    )


def test_staff_ciphertext_idempotency_and_unchanged_replay(staff):
    app, client, tenant, headers, job = staff
    headers = headers | {"Idempotency-Key": "create"}
    result = client.post("/v1/candidate-cases", headers=headers, json=payload(job))
    assert result.status_code == 201
    assert result.json()["email"] == payload(job)["email"]
    replay = client.post("/v1/candidate-cases", headers=headers, json=payload(job))
    assert replay.json() == result.json() and replay.headers["Idempotent-Replayed"] == "true"
    with app.state.session_factory() as s:
        row = s.get(CandidateCase, result.json()["id"])
        key = s.get(CandidateDataKey, row.id)
        raw = app.state.key_service.unwrap_deks(tenant["id"], [key.wrapped_dek])[0]
        assert all(
            getattr(row, col).startswith(b"v1:")
            for col in ("first_name_enc", "last_name_enc", "email_enc")
        )
        assert len(row.email_bidx) == 32 and len(row.name_tokens_bidx) == 2
        body = s.scalar(select(IdempotencyRecord))
        assert body.subject_id == row.id and body.body is None
        assert (
            open_value(
                body.body_enc,
                raw,
                aad=associated_data(
                    table="idempotency_records",
                    column="body_enc",
                    tenant_id=tenant["id"],
                    row_id=body.id,
                ),
            )
            == result.content.decode()
        )
    transition = client.patch(
        f"/v1/candidate-cases/{row.id}/stage",
        headers=headers | {"Idempotency-Key": "transition"},
        json={"target_stage": "screening", "expected_version": 1},
    )
    assert transition.status_code == 200
    with app.state.session_factory() as s:
        record = s.scalar(select(IdempotencyRecord).where(IdempotencyRecord.key == "transition"))
        assert record.subject_id == row.id and record.body_enc.startswith(b"v1:")


@pytest.mark.parametrize("failure", ["generate", "index", "body"])
def test_crypto_failure_rolls_back_entire_keyed_command(staff, monkeypatch, failure):
    app, client, _, headers, job = staff

    def unavailable(*args, **kwargs):
        raise KeyServiceUnavailable() from None

    if failure == "generate":
        monkeypatch.setattr(app.state.key_service, "generate_dek", unavailable)
    elif failure == "index":
        monkeypatch.setattr(app.state.key_service, "blind_index", unavailable)
    else:
        original = CandidatePiiVault._seal

        def seal(self, value, key, table, *args):
            if table == "idempotency_records":
                unavailable()
            return original(self, value, key, table, *args)

        monkeypatch.setattr(CandidatePiiVault, "_seal", seal)
    response = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "failure"}, json=payload(job)
    )
    assert response.status_code == 503
    assert response.json()["type"].endswith("#key-service-unavailable")
    with app.state.session_factory() as s:
        for model in (CandidateCase, CandidateConsent, CandidateDataKey, IdempotencyRecord):
            assert s.scalar(select(func.count()).select_from(model)) == 0
        assert (
            s.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(AuditEvent.action == "candidate_case.created")
            )
            == 0
        )
        assert (
            s.scalar(
                select(func.count())
                .select_from(OutboxEvent)
                .where(OutboxEvent.topic == "candidate_case.created.v1")
            )
            == 0
        )


def test_careers_consent_is_encrypted_and_crypto_failure_atomic(staff, tmp_path, monkeypatch):
    app, client, tenant, headers, job = staff
    client.patch(
        f"/v1/requisitions/{job['id']}/publication", headers=headers, json={"published": True}
    )
    original = CandidatePiiVault._seal

    def fail_consent(self, value, key, table, *args):
        if table == "candidate_consents":
            raise KeyServiceUnavailable() from None
        return original(self, value, key, table, *args)

    with monkeypatch.context() as patch:
        patch.setattr(CandidatePiiVault, "_seal", fail_consent)
        result = apply((app, client, tenant, headers, job, tmp_path))
        assert result.status_code == 503
    with app.state.session_factory() as s:
        assert s.scalar(select(func.count()).select_from(CandidateCase)) == 0
        assert s.scalar(select(func.count()).select_from(CandidateDataKey)) == 0
    result = apply((app, client, tenant, headers, job, tmp_path))
    assert result.status_code == 202
    with app.state.session_factory() as s:
        consent = s.scalar(select(CandidateConsent))
        assert consent.text_enc.startswith(b"v1:")
        key = s.get(CandidateDataKey, consent.candidate_case_id)
        raw = app.state.key_service.unwrap_deks(tenant["id"], [key.wrapped_dek])[0]
        assert open_value(
            consent.text_enc,
            raw,
            aad=associated_data(
                table="candidate_consents",
                column="text_enc",
                tenant_id=tenant["id"],
                row_id=consent.candidate_case_id,
            ),
        ) == render_consent(tenant["name"], None)


def test_complete_rejects_nested_pii_without_subject(staff):
    app, *_ = staff
    with app.state.session_factory() as s:
        with pytest.raises(PiiIntegrityError):
            _complete(s, "unused", Response(content='{"items":[{"email":"x","first_name":"y"}]}'))


@pytest.mark.parametrize("end", ["commit", "rollback", "close"])
def test_dek_cache_zeroed_at_transaction_end(staff, end):
    app, client, _, headers, job = staff
    result = client.post("/v1/candidate-cases", headers=headers, json=payload(job))
    s = app.state.session_factory()
    try:
        s.info["key_service"] = app.state.key_service
        row = s.get(CandidateCase, result.json()["id"])
        key = CandidatePiiVault(s)._key(row)
        assert any(key)
        getattr(s, end)()
        assert not any(key) and "pii_deks" not in s.info
    finally:
        s.close()
