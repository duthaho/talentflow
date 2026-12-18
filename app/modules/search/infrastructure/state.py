"""Column-only reads: no ciphertext, blind indexes or key-service access."""

from contextlib import contextmanager
from datetime import datetime

from sqlalchemy import select

from app.modules.candidates.persistence import CandidateCase
from app.modules.interviews.persistence import Interview, InterviewFeedback
from app.modules.offers.persistence import Offer
from app.modules.organization.persistence import Requisition, Tenant
from app.modules.search.domain.document import CandidateSearchDocument
from app.shared.tenant_context import bind_tenant


class CandidateSnapshot:
    def __init__(self, session, tenant_id):
        self.session, self.tenant_id = session, tenant_id

    def case_ids(self):
        return self.session.scalars(
            select(CandidateCase.id)
            .where(
                CandidateCase.tenant_id == self.tenant_id,
                CandidateCase.anonymized_at.is_(None),
            )
            .order_by(CandidateCase.id)
        ).all()

    def case_for_offer(self, offer_id):
        return self.session.scalar(
            select(Offer.candidate_case_id).where(
                Offer.id == offer_id, Offer.tenant_id == self.tenant_id
            )
        )

    def document(self, case_id: str, now: datetime):
        case = self.session.execute(
            select(
                CandidateCase.id,
                CandidateCase.tenant_id,
                CandidateCase.requisition_id,
                Requisition.title,
                Requisition.department,
                CandidateCase.stage,
                CandidateCase.source,
                CandidateCase.created_at,
                CandidateCase.terminal_at,
            )
            .join(
                Requisition,
                (Requisition.id == CandidateCase.requisition_id)
                & (Requisition.tenant_id == CandidateCase.tenant_id),
            )
            .where(
                CandidateCase.id == case_id,
                CandidateCase.tenant_id == self.tenant_id,
                CandidateCase.anonymized_at.is_(None),
            )
        ).one_or_none()
        if case is None:
            return None
        offer_status = self.session.scalar(
            select(Offer.status).where(
                Offer.candidate_case_id == case_id, Offer.tenant_id == self.tenant_id
            )
        )
        recommendation = self.session.scalar(
            select(InterviewFeedback.recommendation)
            .join(Interview, Interview.id == InterviewFeedback.interview_id)
            .where(
                Interview.candidate_case_id == case_id,
                Interview.tenant_id == self.tenant_id,
                InterviewFeedback.tenant_id == self.tenant_id,
            )
            .order_by(InterviewFeedback.submitted_at.desc(), InterviewFeedback.id.desc())
            .limit(1)
        )
        return CandidateSearchDocument(
            tenant_id=case.tenant_id,
            candidate_case_id=case.id,
            requisition_id=case.requisition_id,
            requisition_title=case.title,
            requisition_department=case.department,
            stage=case.stage,
            source=case.source,
            offer_status=offer_status or "none",
            latest_recommendation=recommendation,
            created_at=case.created_at,
            terminal_at=case.terminal_at,
            projected_at=now,
        )


class SqlCandidateStateReader:
    def __init__(self, sessions):
        self.sessions = sessions

    @contextmanager
    def snapshot(self, tenant_id):
        with self.sessions() as session:
            bind_tenant(session, tenant_id)
            if session.get_bind().dialect.name == "postgresql":
                session.connection(
                    execution_options={
                        "isolation_level": "REPEATABLE READ",
                        "postgresql_readonly": True,
                    }
                )
            yield CandidateSnapshot(session, tenant_id)

    def tenant_ids(self):
        with self.sessions() as session:
            return session.scalars(select(Tenant.id).order_by(Tenant.id)).all()
