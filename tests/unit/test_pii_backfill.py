"""CLI proofs use a real SQLite transaction and the semantic memory KeyService."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.modules.candidates.infrastructure.pii_backfill import CandidateCase, CandidateConsent
from app.modules.candidates.persistence import CandidateDataKey
from app.modules.organization.persistence import Requisition, Tenant, User
from app.shared.crypto.memory import InMemoryKeyService
from app.shared.idempotency import IdempotencyRecord
from app.shared.models import Base
from app.workers import pii_backfill
from tests.postgres import migrate_schema


def test_cli_verify_run_resume_and_invalid_batch(tmp_path, monkeypatch, capsys):
    url = f"sqlite:///{tmp_path / 'backfill.db'}"
    monkeypatch.setenv("WORKER_DATABASE_URL", url)
    engine = create_engine(url)
    migrate_schema(engine, "d214a001")
    tenant, case = str(uuid4()), str(uuid4())
    with Session(engine) as s, s.begin():
        s.add(Tenant(id=tenant, name="Test", slug="test"))
        s.add(User(id="staff", email="staff@example.test"))
        s.flush()
        s.add(
            Requisition(
                id="job", tenant_id=tenant, title="Test", department="Test", created_by="staff"
            )
        )
        s.flush()
        s.add(
            CandidateCase(
                id=case,
                tenant_id=tenant,
                requisition_id="job",
                first_name="Test",
                last_name="Candidate",
                email="test@example.test",
                created_by="staff",
            )
        )
        s.flush()
        s.add(
            CandidateConsent(
                candidate_case_id=case,
                tenant_id=tenant,
                version="v1",
                text="Consent",
                accepted_at=datetime.now(UTC),
            )
        )
        s.add(
            IdempotencyRecord(
                id="command",
                tenant_id=tenant,
                actor_id="staff",
                key="create",
                fingerprint="a" * 64,
                state="completed",
                expires_at=datetime.now(UTC) + timedelta(days=1),
                body={"id": case, "first_name": "Test", "email": "test@example.test"},
            )
        )
    service = InMemoryKeyService()
    service.provision_tenant_keys(tenant)
    monkeypatch.setattr(pii_backfill, "build_key_service", lambda settings: service)
    assert pii_backfill.main(["--verify"]) == 1
    assert "Incomplete live candidates: 1" in capsys.readouterr().out
    assert pii_backfill.main(["--batch-size", "1", "--tenant", tenant]) == 0
    assert "Backfilled candidates: 1" in capsys.readouterr().out
    assert pii_backfill.main(["--verify"]) == 0
    assert "Incomplete live candidates: 0" in capsys.readouterr().out
    assert pii_backfill.main([]) == 0
    assert "Backfilled candidates: 0" in capsys.readouterr().out
    with Session(engine) as s:
        assert s.scalar(select(func.count()).select_from(CandidateDataKey)) == 1
        assert s.get(CandidateCase, case).first_name_enc.startswith(b"v1:")
        assert s.get(CandidateConsent, case).text_enc.startswith(b"v1:")
        body = s.get(IdempotencyRecord, "command")
        assert body.subject_id == case and body.body_enc.startswith(b"v1:")
    with pytest.raises(SystemExit) as error:
        pii_backfill.main(["--batch-size", "0"])
    assert error.value.code == 2
    engine.dispose()


@pytest.mark.parametrize("args", [[], ["--verify"]])
def test_retired_backfill_refuses_contracted_schema_before_key_access(
    tmp_path, monkeypatch, capsys, args
):
    url = f"sqlite:///{tmp_path / 'contracted.db'}"
    monkeypatch.setenv("WORKER_DATABASE_URL", url)
    engine = create_engine(url)
    Base.metadata.create_all(engine)

    def no_key_access(*args):
        raise AssertionError("Retired backfill must not load key credentials")

    monkeypatch.setattr(pii_backfill, "build_key_service", no_key_access)
    assert pii_backfill.main(args) == 2
    assert "Backfill is retired after d68a002" in capsys.readouterr().out
    engine.dispose()
