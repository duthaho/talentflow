"""Read cutover acceptance on migrated PostgreSQL and real OpenBao policies."""

import os
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select, text
from sqlalchemy.orm import Session

from app.main import create_app
from app.modules.attachments.infrastructure.filesystem_storage import LocalAttachmentStorage
from app.modules.candidates.infrastructure.sqlalchemy_repository import (
    SqlAlchemyCandidateRepository,
)
from app.modules.candidates.persistence import CandidateCase, CandidateDataKey
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.onboarding.infrastructure.candidates import SqlCandidatesReader
from app.modules.retention.infrastructure.sqlalchemy_repository import SqlAlchemyRetentionRepository
from app.shared.crypto.ports import KeyDestroyed
from app.shared.idempotency import IdempotencyRecord
from app.shared.settings import Settings
from app.shared.tenant_context import bind_tenant
from tests.integration.test_pii_expand_openbao import graph as graph_fixture
from tests.integration.test_pii_openbao import bao as bao_fixture

bao = bao_fixture
graph = graph_fixture
pytestmark = pytest.mark.pii_openbao


@pytest.fixture
def real_api(graph, bao, monkeypatch):
    setup, sessions, tenants, user, job = graph
    api = bao[1]["tf-api"]
    monkeypatch.setenv("OPENBAO_ROLE_ID", api._role_id)
    monkeypatch.setenv("OPENBAO_SECRET_ID", api._secret_id)
    app = create_app(
        sessions.kw["bind"].url.render_as_string(hide_password=False),
        Settings(
            app_env="test",
            rate_limit_enabled=False,
            key_service_backend="openbao",
            openbao_addr=os.environ["PII_OPENBAO_TEST_ADDR"],
        ),
    )
    with TestClient(app) as client:
        headers = {"X-Tenant-Id": tenants[0], "X-Actor-Id": user}
        body = dict(
            requisition_id=job, first_name="Nguyen Van", last_name="An", email="an.nguyen@acme.test"
        )
        result = client.post(
            "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "read-cutover"}, json=body
        )
        assert result.status_code == 201, result.text
        yield app, client, headers, body, result.json()["id"]


def test_real_pg_contains_all_and_page_batch(graph, bao, monkeypatch):
    setup, sessions, tenants, user, job = graph
    api = bao[1]["tf-api"]
    with Session(setup) as s, s.begin():
        vault = CandidatePiiVault(s, api)
        for index in range(100):
            vault.add(
                CandidateCase(
                    id=str(uuid4()),
                    tenant_id=tenants[0],
                    requisition_id=job,
                    first_name="Nguyen Van",
                    last_name="An" if index == 0 else "Binh",
                    email=f"case{index}@example.test",
                    stage="hired",
                    created_by=user,
                )
            )
    unwrap = Mock(wraps=api.unwrap_deks)
    monkeypatch.setattr(api, "unwrap_deks", unwrap)
    with sessions() as s:
        bind_tenant(s, tenants[0])
        s.info["key_service"] = api
        repository = SqlAlchemyCandidateRepository(s)
        page = repository.list_page(
            tenant_id=tenants[0], stage=None, requisition_id=None, cursor=None, limit=100
        )
        assert len(page.items) == page.total == 100
        assert unwrap.call_count == 1 and len(unwrap.call_args.args[1]) == 100
        matched = repository.list_page(
            tenant_id=tenants[0],
            stage=None,
            requisition_id=None,
            cursor=None,
            limit=100,
            q="An Nguyen",
        )
        assert matched.total == 1 and matched.items[0].last_name == "An"
        assert unwrap.call_count == 1
        # Workers receive the same plaintext, but never persist a snapshot.
        assert (
            SqlCandidatesReader(s).snapshot(tenants[0], matched.items[0].id).first_name
            == "Nguyen Van"
        )
    with Session(setup) as s:
        assert "gin" in s.scalar(
            text(
                "SELECT indexdef FROM pg_indexes WHERE schemaname=current_schema() AND indexname='ix_candidate_cases_name_tokens_bidx'"
            )
        )
        assert {
            tuple(i["column_names"])
            for i in inspect(setup).get_unique_constraints("candidate_cases")
        } >= {("tenant_id", "email_bidx")}
        assert ("tenant_id", "email") not in {
            tuple(i["column_names"])
            for i in inspect(setup).get_unique_constraints("candidate_cases")
        }


def test_real_outage_candidate_operations_and_recovery(real_api, graph, bao):
    app, client, headers, body, case_id = real_api
    compose = bao[2]
    compose("stop", "openbao")
    try:
        for path, params in [
            (f"/v1/candidate-cases/{case_id}", {}),
            ("/v1/candidate-cases", {}),
            ("/v1/candidate-cases", {"q": "Nguyen"}),
            ("/v1/candidate-cases", {"q": body["email"]}),
        ]:
            response = client.get(path, headers=headers, params=params)
            assert response.status_code == 503, response.text
            assert response.json()["type"].endswith("#key-service-unavailable")
            assert response.headers["Retry-After"] == "5"
        response = client.post(
            "/v1/candidate-cases", headers=headers, json=body | {"email": "absent@example.test"}
        )
        assert response.status_code == 503
        assert (
            client.post(
                "/v1/candidate-cases",
                headers=headers | {"Idempotency-Key": "read-cutover"},
                json=body,
            ).status_code
            == 503
        )
        assert client.get("/v1/requisitions", headers=headers).status_code == 200
        assert client.get("/health/ready").json()["checks"]["key_service"] == "down"
        with Session(graph[0]) as s:
            assert s.scalar(select(func.count()).select_from(CandidateCase)) == 1
            assert s.scalar(select(func.count()).select_from(CandidateDataKey)) == 1
    finally:
        compose("start", "openbao")
        compose("run", "--rm", "-T", "openbao-init")
    assert (
        client.get(f"/v1/candidate-cases/{case_id}", headers=headers).json()["email"]
        == body["email"]
    )


def test_real_crypto_shred_rollback_live_keys_and_backup_boundary(real_api, graph, bao, tmp_path):
    app, client, headers, body, case_id = real_api
    setup = graph[0]
    api = bao[1]["tf-api"]
    tenant = headers["X-Tenant-Id"]
    with Session(setup) as s, s.begin():
        row = s.get(CandidateCase, case_id)
        row.stage = "rejected"
        row.terminal_at = datetime.now(UTC) - timedelta(days=2)
        saved_wrap = s.get(CandidateDataKey, case_id).wrapped_dek
        saved_ciphertext, saved_index, tokens = row.email_enc, row.email_bidx, row.name_tokens_bidx

    def purge(s):
        return SqlAlchemyRetentionRepository(
            s, attachment_storage=LocalAttachmentStorage(str(tmp_path))
        ).purge_due(tenant_id=tenant, now=datetime.now(UTC))

    with Session(setup) as s:
        assert purge(s) == [case_id]
        s.flush()
        s.rollback()  # Inject a failure before commit: the whole purge must roll back.
    with Session(setup) as s:
        assert s.get(CandidateDataKey, case_id) is not None
        assert s.get(CandidateCase, case_id).anonymized_at is None
        assert purge(s) == [case_id]
        s.commit()
    with Session(setup) as s:
        row = s.get(CandidateCase, case_id)
        assert row.email_enc is row.email_bidx is row.first_name is None
        assert row.name_tokens_bidx == []
        with pytest.raises(KeyDestroyed):
            CandidatePiiVault(s, api)._key(row)
        record = s.scalar(select(IdempotencyRecord))
        assert (
            record.state == "shredded" and record.body_enc is record.body is record.headers is None
        )
        assert (
            s.scalar(select(CandidateCase.id).where(CandidateCase.email_bidx == saved_index))
            is None
        )
        assert all(token not in (row.name_tokens_bidx or []) for token in tokens)
        assert purge(s) == []
    assert (
        client.get(f"/v1/candidate-cases/{case_id}", headers=headers).json()["first_name"]
        == "Redacted"
    )
    for q in (body["email"], "Nguyen An"):
        assert (
            client.get("/v1/candidate-cases", headers=headers, params={"q": q}).json()["total"] == 0
        )
    replay = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "read-cutover"}, json=body
    )
    assert replay.status_code == 404 and replay.json()["type"].endswith(
        "#idempotency-result-purged"
    )
    new = client.post("/v1/candidate-cases", headers=headers, json=body)
    assert new.status_code == 201 and new.json()["id"] != case_id
    # Honest boundary: a saved pre-purge wrap remains decryptable until backups expire.
    from app.shared.crypto.envelope import associated_data, open_value

    raw = api.unwrap_deks(tenant, [saved_wrap])[0]
    try:
        assert (
            open_value(
                saved_ciphertext,
                raw,
                aad=associated_data(
                    table="candidate_cases", column="email_enc", tenant_id=tenant, row_id=case_id
                ),
            )
            == body["email"]
        )
    finally:
        raw[:] = b"\0" * len(raw)


def test_real_concurrent_staff_duplicates_use_blind_index(real_api, graph):
    from concurrent.futures import ThreadPoolExecutor

    app, client, headers, body, _ = real_api
    body = body | {"email": "race@example.test"}
    # Independent requests/transactions must agree even when both prechecks miss.
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [
            pool.submit(
                client.post, "/v1/candidate-cases", headers=headers, json=body | {"email": email}
            )
            for email in ("race@example.test", " RACE@EXAMPLE.TEST ")
        ]
        results = [f.result(timeout=20) for f in futures]
    assert sorted(r.status_code for r in results) == [201, 409], [r.text for r in results]
    with Session(graph[0]) as s:
        assert s.scalar(select(func.count()).select_from(CandidateCase)) == 2
        assert s.scalar(select(func.count()).select_from(CandidateDataKey)) == 2


def test_real_cross_tenant_same_email_is_independent(real_api, graph):
    from app.modules.organization.persistence import Requisition

    _, client, headers, body, first = real_api
    setup, _, tenants, _, _ = graph
    with Session(setup) as s:
        foreign_job = s.scalar(select(Requisition.id).where(Requisition.tenant_id == tenants[1]))
    foreign = headers | {"X-Tenant-Id": tenants[1]}
    result = client.post(
        "/v1/candidate-cases", headers=foreign, json=body | {"requisition_id": foreign_job}
    )
    assert result.status_code == 201, result.text
    assert client.get(f"/v1/candidate-cases/{first}", headers=foreign).status_code == 404
    with Session(setup) as s:
        assert (
            s.get(CandidateCase, first).email_bidx
            != s.get(CandidateCase, result.json()["id"]).email_bidx
        )
