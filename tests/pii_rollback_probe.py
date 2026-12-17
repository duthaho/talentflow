"""Executed in an archived 1f32ac4 tree against the upgraded disposable DB."""

import json
import os
from unittest.mock import Mock

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import create_app
from app.modules.candidates.persistence import CandidateCase
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.notifications.application.email_delivery import EmailDeliverySender
from app.modules.notifications.persistence import NotificationDelivery
from app.modules.onboarding.infrastructure.candidates import SqlCandidatesReader
from app.shared.crypto.factory import build_key_service
from app.shared.settings import Settings

context = json.loads(os.environ["ROLLBACK_CONTEXT"])
headers, body, case_id = (context[key] for key in ("headers", "body", "case_id"))
settings = Settings(
    app_env="test",
    rate_limit_enabled=False,
    key_service_backend="openbao",
    openbao_addr=os.environ["PII_OPENBAO_TEST_ADDR"],
)
app = create_app(os.environ["ROLLBACK_DATABASE_URL"], settings)
with TestClient(app) as client:
    detail = client.get(f"/v1/candidate-cases/{case_id}", headers=headers)
    assert detail.status_code == 200 and detail.json()["email"] == body["email"]
    assert detail.json()["consent"]["text"] == "MigrationConsentSentinel"
    found = client.get("/v1/candidate-cases", headers=headers, params={"q": body["email"]})
    assert found.status_code == 200 and found.json()["total"] == 1
    replay = client.post(
        "/v1/candidate-cases", headers=headers | {"Idempotency-Key": "read-cutover"}, json=body
    )
    assert replay.status_code == 201 and replay.headers["Idempotent-Replayed"] == "true"
    assert replay.json()["email"] == body["email"]
    created = client.post(
        "/v1/candidate-cases", headers=headers, json=body | {"email": "rollback-staff@example.test"}
    )
    assert created.status_code == 201
    job = context["job"]
    assert (
        client.patch(
            f"/v1/requisitions/{job}/publication", headers=headers, json={"published": True}
        ).status_code
        == 200
    )
    tenant = headers["X-Tenant-Id"]
    # Existing-email careers lookup must find the ciphertext-only case.
    for email in (body["email"], "rollback-careers@example.test"):
        applied = client.post(
            f"/v1/public/tenants/{tenant}/requisitions/{job}/applications",
            data=dict(
                first_name="Rollback",
                last_name="Applicant",
                email=email,
                consent_version="careers-v1",
                consent_accepted="true",
                website="",
            ),
            files={"cv": ("resume.pdf", b"%PDF-1.4\nsynthetic\n", "application/pdf")},
        )
        assert applied.status_code == 202, applied.text
engine = create_engine(os.environ["ROLLBACK_WORKER_URL"])
service = build_key_service(settings)
sessions = sessionmaker(engine, info={"key_service": service})
try:
    with sessions() as session:
        # The actual old ORM sees NULLs, yet workers read plaintext correctly.
        row = session.get(CandidateCase, case_id)
        assert row.first_name is row.last_name is row.email is None
        assert (
            CandidatePiiVault(session).open_cases(tenant, [row])[case_id]["email"] == body["email"]
        )
        snapshot = SqlCandidatesReader(session).snapshot(tenant, case_id)
        assert snapshot.email == body["email"] and snapshot.first_name == body["first_name"]
    with sessions.begin() as session:
        delivery = NotificationDelivery(
            tenant_id=tenant,
            recipient_id=context["user"],
            kind="onboarding_ready",
            payload_json={
                "candidate_case_id": case_id,
                "start_date": "2027-01-01",
                "task_keys": ["welcome"],
            },
        )
        session.add(delivery)
        session.flush()
        session.expunge(delivery)
    sender = Mock()
    EmailDeliverySender(sessions, sender)(delivery)
    assert body["first_name"] in sender.send.call_args.kwargs["text"]
finally:
    engine.dispose()
    service.close()
