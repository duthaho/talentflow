"""Always-on SQL projection checks; Postgres RLS/races remain in real-service acceptance."""

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from app.modules.candidates.persistence import CandidateCase
from app.modules.interviews.persistence import Interview, InterviewFeedback
from app.modules.offers.persistence import Offer
from app.modules.search.infrastructure.state import SqlCandidateStateReader
from tests.integration.test_candidate_pii_reads import created as created_fixture
from tests.integration.test_candidate_pii_writes import staff as staff_fixture

created = created_fixture
staff = staff_fixture


def test_reader_projects_current_aggregates_without_decrypting_and_excludes_erased(created):
    app, _, tenant, headers, body, case_id = created
    sessions = app.state.session_factory
    reader = SqlCandidateStateReader(sessions)
    now = datetime.now(UTC)
    interview_id, newer_id, offer_id = str(uuid4()), str(uuid4()), str(uuid4())
    with sessions.begin() as session:
        session.add(
            Interview(
                id=interview_id,
                tenant_id=tenant["id"],
                candidate_case_id=case_id,
                interviewer_id=headers["X-Actor-Id"],
                created_by=headers["X-Actor-Id"],
                scheduled_at=now,
            )
        )
        session.flush()
        session.add(
            InterviewFeedback(
                id=str(uuid4()),
                tenant_id=tenant["id"],
                interview_id=interview_id,
                interviewer_id=headers["X-Actor-Id"],
                score=1,
                recommendation="no_hire",
                comments="Feedbacksecretcanary",
                submitted_at=now - timedelta(days=1),
            )
        )
        # Feedback is unique per interview; create the newer interview separately.
        session.add(
            Interview(
                id=newer_id,
                tenant_id=tenant["id"],
                candidate_case_id=case_id,
                interviewer_id=headers["X-Actor-Id"],
                created_by=headers["X-Actor-Id"],
                scheduled_at=now,
            )
        )
        session.flush()
        session.add(
            InterviewFeedback(
                id=str(uuid4()),
                tenant_id=tenant["id"],
                interview_id=newer_id,
                interviewer_id=headers["X-Actor-Id"],
                score=4,
                recommendation="hire",
                comments="Latestsecretcanary",
                submitted_at=now,
            )
        )
        session.add(
            Offer(
                id=offer_id,
                tenant_id=tenant["id"],
                candidate_case_id=case_id,
                title="Offer",
                annual_salary=99999,
                currency="USD",
                status="approved",
                created_by=headers["X-Actor-Id"],
            )
        )

    assert tenant["id"] in reader.tenant_ids()
    with reader.snapshot(tenant["id"]) as state:
        assert state.case_ids() == [case_id]
        assert state.case_for_offer(offer_id) == case_id
        assert state.case_for_offer(str(uuid4())) is None
        projected = state.document(case_id, now)
        assert projected.requisition_title == "Engineer"
        assert projected.requisition_department == "Test"
        assert projected.latest_recommendation == "hire"
        assert projected.offer_status == "approved"
        assert projected.skills == ()
        serialized = str(projected.source_fields())
        assert all(body[field] not in serialized for field in ("first_name", "last_name", "email"))
        assert "secretcanary" not in serialized
    with reader.snapshot("another-tenant") as state:
        assert state.case_ids() == []
        assert state.case_for_offer(offer_id) is None
        assert state.document(case_id, now) is None
    with sessions.begin() as session:
        session.get(CandidateCase, case_id).anonymized_at = now
    with reader.snapshot(tenant["id"]) as state:
        assert state.case_ids() == []
        assert state.document(case_id, now) is None
