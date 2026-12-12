"""Worker snapshots and rendering decrypt at execution time and fail closed."""

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.modules.candidates.persistence import CandidateCase
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.notifications.application.email_delivery import EmailDeliverySender
from app.modules.notifications.persistence import NotificationDelivery
from app.modules.onboarding.infrastructure.candidates import SqlCandidatesReader
from app.modules.organization.persistence import User
from app.shared.crypto.ports import KeyServiceUnavailable, PiiIntegrityError
from tests.integration.test_candidate_pii_reads import created as created_fixture
from tests.integration.test_candidate_pii_writes import staff as staff_fixture

created = created_fixture
staff = staff_fixture


@pytest.fixture
def worker(created):
    app, _, tenant, headers, body, case_id = created
    sessions = app.state.session_factory
    sessions.configure(info={"key_service": app.state.key_service})
    with sessions.begin() as s:
        s.get(User, headers["X-Actor-Id"]).email = "staff@example.test"
        row = s.get(CandidateCase, case_id)
        row.first_name = row.last_name = row.email = "wrong plaintext source"
        delivery = NotificationDelivery(
            tenant_id=tenant["id"],
            recipient_id=headers["X-Actor-Id"],
            kind="onboarding_ready",
            payload_json={
                "candidate_case_id": case_id,
                "start_date": "2027-01-01",
                "task_keys": ["welcome"],
            },
        )
        s.add(delivery)
        s.flush()
    return app, tenant["id"], case_id, body, sessions, delivery


def test_notification_decrypts_only_names_at_send_time(worker):
    _, _, case_id, _, sessions, delivery = worker
    with sessions.begin() as s:
        s.get(CandidateCase, case_id).email_enc = b"unreadable email is not needed for this email"
    adapter = Mock()
    EmailDeliverySender(sessions, adapter)(delivery)
    sent = adapter.send.call_args.kwargs
    assert sent["recipient"] == "staff@example.test"
    assert "Nguyen Van An" in sent["text"]
    assert "wrong plaintext" not in sent["text"]
    assert delivery.payload_json == {
        "candidate_case_id": case_id,
        "start_date": "2027-01-01",
        "task_keys": ["welcome"],
    }


def test_notification_never_sends_generic_success_on_key_outage(worker, monkeypatch):
    app, _, _, _, sessions, delivery = worker

    def unavailable(*args):
        raise KeyServiceUnavailable() from None

    monkeypatch.setattr(app.state.key_service, "unwrap_deks", unavailable)
    adapter = Mock()
    with pytest.raises(KeyServiceUnavailable):
        EmailDeliverySender(sessions, adapter)(delivery)
    adapter.send.assert_not_called()


def test_anonymized_notification_needs_no_key_service(worker, monkeypatch):
    app, _, case_id, _, sessions, delivery = worker
    with sessions.begin() as s:
        s.get(CandidateCase, case_id).anonymized_at = datetime.now(UTC)
    monkeypatch.setattr(
        app.state.key_service, "unwrap_deks", Mock(side_effect=AssertionError("no key call"))
    )
    adapter = Mock()
    EmailDeliverySender(sessions, adapter)(delivery)
    assert "a new hire" in adapter.send.call_args.kwargs["text"]
    assert "Nguyen" not in adapter.send.call_args.kwargs["text"]


def test_onboarding_snapshot_uses_ciphertext_and_ownership(worker):
    _, tenant, case_id, body, sessions, _ = worker
    with sessions() as s:
        reader = SqlCandidatesReader(s)
        snapshot = reader.snapshot(tenant, case_id)
        assert (snapshot.first_name, snapshot.last_name, snapshot.email) == (
            body["first_name"],
            body["last_name"],
            body["email"],
        )
        assert reader.snapshot("foreign", case_id) is None
        s.get(CandidateCase, case_id).anonymized_at = datetime.now(UTC)
        s.flush()
        assert reader.snapshot(tenant, case_id) is None


def test_onboarding_outage_raises_instead_of_plaintext_snapshot(worker, monkeypatch):
    app, tenant, case_id, _, sessions, _ = worker

    def unavailable(*args):
        raise KeyServiceUnavailable() from None

    monkeypatch.setattr(app.state.key_service, "unwrap_deks", unavailable)
    with sessions() as s, pytest.raises(KeyServiceUnavailable):
        SqlCandidatesReader(s).snapshot(tenant, case_id)


def test_malformed_batch_unwrap_zeros_partial_keys_and_caches_nothing(worker, monkeypatch):
    app, tenant, case_id, _, sessions, _ = worker
    partial = [bytearray(b"a" * 32), bytearray(b"b" * 32)]
    monkeypatch.setattr(app.state.key_service, "unwrap_deks", lambda *args: partial)
    with sessions() as s:
        with pytest.raises(PiiIntegrityError):
            CandidatePiiVault(s).open_cases(tenant, [s.get(CandidateCase, case_id)])
        assert s.info["pii_deks"] == {}
    assert all(not any(key) for key in partial)


def test_foreign_consent_and_missing_request_context_fail_before_crypto(worker):
    app, tenant, case_id, _, sessions, _ = worker
    with sessions() as s:
        vault = CandidatePiiVault(s)
        row = s.get(CandidateCase, case_id)
        consent = SimpleNamespace(tenant_id="foreign", candidate_case_id=case_id)
        with pytest.raises(PiiIntegrityError):
            vault.open_consent(row, consent)
        s.info["event_request"] = SimpleNamespace(state=SimpleNamespace())
        with pytest.raises(PiiIntegrityError):
            CandidatePiiVault(s, app.state.key_service).open_cases(tenant, [row])


def test_purge_evicts_and_zeros_a_key_already_read_in_the_same_uow(worker):
    from datetime import timedelta

    from app.modules.retention.infrastructure.sqlalchemy_repository import (
        SqlAlchemyRetentionRepository,
    )
    from app.modules.retention.persistence import RetentionPolicy

    _, tenant, case_id, _, sessions, _ = worker
    with sessions() as s:
        row = s.get(CandidateCase, case_id)
        CandidatePiiVault(s).open_cases(tenant, [row])
        raw = s.info["pii_deks"][(tenant, case_id)]
        row.stage = "rejected"
        row.terminal_at = datetime.now(UTC) - timedelta(days=2)
        s.add(RetentionPolicy(tenant_id=tenant, retention_days=1))
        s.flush()
        assert SqlAlchemyRetentionRepository(s, attachment_storage=Mock()).purge_due(
            tenant_id=tenant, now=datetime.now(UTC)
        ) == [case_id]
        assert (tenant, case_id) not in s.info["pii_deks"] and not any(raw)
        s.rollback()


def test_wrong_tenant_row_is_rejected_before_batch_unwrap(worker, monkeypatch):
    app, tenant, case_id, _, sessions, _ = worker
    unwrap = Mock(side_effect=AssertionError("must not call OpenBao"))
    monkeypatch.setattr(app.state.key_service, "unwrap_deks", unwrap)
    with sessions() as s:
        row = s.get(CandidateCase, case_id)
        row.tenant_id = "foreign"
        with pytest.raises(PiiIntegrityError):
            CandidatePiiVault(s).open_cases(tenant, [row])
    unwrap.assert_not_called()


def test_onboarding_claim_outage_rolls_back_lease_and_recovers(worker, monkeypatch):
    from uuid import uuid4

    from sqlalchemy import select

    from app.modules.onboarding.infrastructure.models import Step
    from app.modules.onboarding.infrastructure.repository import SqlAlchemySagaRepository

    app, tenant, case_id, body, sessions, _ = worker
    now = datetime.now(UTC)
    repository = SqlAlchemySagaRepository(sessions)
    with sessions.begin() as s:
        s.get(CandidateCase, case_id).stage = "hired"
        s.flush()
        assert (
            repository.start(
                s,
                {
                    "id": str(uuid4()),
                    "tenantid": tenant,
                    "subject": case_id,
                    "type": "candidate_case.stage_changed.v1",
                    "data": {"to_stage": "hired"},
                    "time": now.isoformat(),
                },
                now,
                True,
            )
            == "started"
        )
    with monkeypatch.context() as m:

        def unavailable(*args):
            raise KeyServiceUnavailable() from None

        m.setattr(app.state.key_service, "unwrap_deks", unavailable)
        with pytest.raises(KeyServiceUnavailable):
            repository.claim(now)
    with sessions() as s:
        step = s.scalar(select(Step).order_by(Step.position))
        assert step.status == "pending" and step.lease_owner is None and step.attempts == 0
    recovered = repository.claim(now)
    assert (
        recovered.person["email"] == body["email"]
        and recovered.person["first_name"] == body["first_name"]
    )
