"""M2 guards and post-contract behavior on disposable PostgreSQL/OpenBao."""

import json
import os
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.modules.candidates.persistence import CandidateConsent
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.notifications.application.email_delivery import EmailDeliverySender
from app.modules.notifications.persistence import NotificationDelivery
from app.modules.onboarding.infrastructure.candidates import SqlCandidatesReader
from app.workers.pii_backfill import main as backfill
from tests.integration.test_pii_plaintext_cutover import (
    migrate,
)
from tests.integration.test_pii_plaintext_cutover import (
    test_catalog_scan_staff_careers_and_negative_controls as catalog_scan,
)
from tests.integration.test_pii_reads_openbao import bao as bao_fixture
from tests.integration.test_pii_reads_openbao import graph as graph_fixture
from tests.integration.test_pii_reads_openbao import real_api as api_fixture
from tests.pii_scan import scan_sentinels
from tests.postgres import isolated_schema, migrate_schema

bao = bao_fixture
graph = graph_fixture
real_api = api_fixture
pytestmark = pytest.mark.pii_openbao
PII_SCHEMA_REVISION = "d216a001"


def assert_contract(setup):
    schema = inspect(setup)
    assert not {"first_name", "last_name", "email"} & {
        column["name"] for column in schema.get_columns("candidate_cases")
    }
    assert "text" not in {column["name"] for column in schema.get_columns("candidate_consents")}
    with setup.connect() as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version")) == "d68a002"
        assert (
            c.scalar(
                text("""
            SELECT convalidated FROM pg_constraint
            WHERE conrelid='candidate_cases'::regclass AND conname='ck_candidate_cases_pii_present'
        """)
            )
            is True
        )


def test_empty_install_and_irreversible_downgrade(graph, monkeypatch):
    with isolated_schema(os.environ["DATABASE_URL"]) as (setup, _):
        migrate_schema(setup)
        assert_contract(setup)
        with pytest.raises(RuntimeError, match="d68a002 is irreversible"):
            migrate(setup, monkeypatch, "-1", down=True)
        assert_contract(setup)
        migrate(setup, monkeypatch, "head")


@pytest.mark.parametrize(
    "missing",
    [
        "first_name_enc",
        "last_name_enc",
        "email_enc",
        "email_bidx",
        "name_tokens_bidx",
        "key",
        "consent",
    ],
)
def test_guard_refuses_one_incomplete_live_row(real_api, graph, monkeypatch, missing):
    _, _, _, body, case_id = real_api
    setup = graph[0]
    with setup.begin() as c:
        c.execute(
            text(
                "UPDATE candidate_cases SET first_name=:first_name,last_name=:last_name,email=:email WHERE id=:id"
            ),
            body | {"id": case_id},
        )
        if missing == "key":
            c.execute(
                text("DELETE FROM candidate_data_keys WHERE candidate_case_id=:id"), {"id": case_id}
            )
        elif missing == "consent":
            c.execute(
                text("""INSERT INTO candidate_consents
                (candidate_case_id,tenant_id,version,text,accepted_at)
                SELECT id,tenant_id,'v1','LegacyConsentSentinel',now() FROM candidate_cases WHERE id=:id
            """),
                {"id": case_id},
            )
        else:
            c.execute(
                text(f"UPDATE candidate_cases SET {missing}=NULL WHERE id=:id"), {"id": case_id}
            )
    with pytest.raises(RuntimeError) as error:
        migrate(setup, monkeypatch, "head")
    cases, consents = (0, 1) if missing == "consent" else (1, 0)
    assert str(error.value) == (
        "Cannot contract candidate PII: incomplete live rows or plaintext replay bodies "
        f"(candidate_cases={cases}, candidate_consents={consents}, idempotency_records=0)"
    )
    with setup.connect() as c:
        assert c.scalar(text("SELECT version_num FROM alembic_version")) == "d216a001"
        assert (
            c.scalar(text("SELECT email FROM candidate_cases WHERE id=:id"), {"id": case_id})
            == body["email"]
        )


@pytest.mark.parametrize("subject", [True, False])
def test_guard_refuses_plaintext_replay_even_with_ciphertext(real_api, graph, monkeypatch, subject):
    setup = graph[0]
    with setup.begin() as c:
        c.execute(
            text("UPDATE idempotency_records SET body=CAST(:body AS json), subject_id=:subject"),
            {
                "body": json.dumps({"nested": [{"email": "ReplaySentinel@example.test"}]}),
                "subject": real_api[4] if subject else None,
            },
        )
    with pytest.raises(
        RuntimeError, match=r"candidate_cases=0, candidate_consents=0, idempotency_records=1"
    ):
        migrate(setup, monkeypatch, "head")


def test_populated_upgrade_purged_rows_smoke_and_catalog_scan(real_api, graph, monkeypatch):
    app, client, headers, body, case_id = real_api
    setup, _, tenants, user, _ = graph
    with Session(setup) as s, s.begin():
        consent = CandidateConsent(
            candidate_case_id=case_id,
            tenant_id=tenants[0],
            version="v1",
            accepted_at=datetime.now(UTC),
        )
        CandidatePiiVault(s, app.state.key_service).consent(consent, text="ContractConsentSentinel")
        s.add(consent)
    # Include an already purged shell with neither ciphertext, indexes nor DEK.
    with setup.begin() as c:
        c.execute(
            text("""INSERT INTO candidate_cases
            (id,tenant_id,requisition_id,stage,version,created_by,created_at,anonymized_at)
            SELECT 'purged',tenant_id,requisition_id,'rejected',1,created_by,now(),now()
            FROM candidate_cases WHERE id=:id"""),
            {"id": case_id},
        )
        c.execute(
            text("""INSERT INTO candidate_consents(candidate_case_id,tenant_id,version,accepted_at)
            SELECT 'purged',tenant_id,'v1',now() FROM candidate_cases WHERE id=:id"""),
            {"id": case_id},
        )
        before = c.execute(
            text(
                "SELECT first_name_enc,last_name_enc,email_enc,email_bidx,name_tokens_bidx FROM candidate_cases WHERE id=:id"
            ),
            {"id": case_id},
        ).one()
    migrate(setup, monkeypatch, "head")
    assert_contract(setup)
    with setup.connect() as c:
        assert (
            before
            == c.execute(
                text(
                    "SELECT first_name_enc,last_name_enc,email_enc,email_bidx,name_tokens_bidx FROM candidate_cases WHERE id=:id"
                ),
                {"id": case_id},
            ).one()
        )
    detail = client.get(f"/v1/candidate-cases/{case_id}", headers=headers)
    assert detail.status_code == 200 and detail.json()["email"] == body["email"]
    assert detail.json()["consent"]["text"] == "ContractConsentSentinel"
    assert (
        client.get("/v1/candidate-cases/purged", headers=headers).json()["first_name"] == "Redacted"
    )
    replay = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "read-cutover"}, json=body
    )
    assert replay.status_code == 201 and replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json()["email"] == body["email"]
    assert (
        client.get("/v1/candidate-cases", headers=headers, params={"q": body["email"]}).json()[
            "total"
        ]
        == 1
    )
    # Existing AC1 staff/careers and negative-control proof now runs after M2.
    catalog_scan(real_api, graph)
    sessions = sessionmaker(setup, info={"key_service": app.state.key_service})
    with sessions() as s:
        assert SqlCandidatesReader(s).snapshot(tenants[0], case_id).email == body["email"]
    with sessions.begin() as s:
        delivery = NotificationDelivery(
            tenant_id=tenants[0],
            recipient_id=user,
            kind="onboarding_ready",
            payload_json={
                "candidate_case_id": case_id,
                "start_date": "2027-01-01",
                "task_keys": ["welcome"],
            },
        )
        s.add(delivery)
        s.flush()
        s.expunge(delivery)
    sender = Mock()
    EmailDeliverySender(sessions, sender)(delivery)
    assert body["first_name"] in sender.send.call_args.kwargs["text"]
    with setup.connect() as c:
        assert (
            scan_sentinels(c, (body["first_name"], body["email"], "ContractConsentSentinel"))[0]
            == set()
        )
    # Enforced on future writes, while NULL purged shells remain valid.
    for column in (
        "first_name_enc",
        "last_name_enc",
        "email_enc",
        "email_bidx",
        "name_tokens_bidx",
    ):
        with setup.begin() as c, pytest.raises(IntegrityError) as error:
            c.execute(
                text(f"UPDATE candidate_cases SET {column}=NULL WHERE id=:id"), {"id": case_id}
            )
        assert error.value.orig.diag.constraint_name == "ck_candidate_cases_pii_present"
    monkeypatch.setenv("WORKER_DATABASE_URL", setup.url.render_as_string(hide_password=False))
    assert backfill(["--verify"]) == 2
