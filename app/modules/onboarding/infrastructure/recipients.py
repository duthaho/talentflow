"""Tenant-scoped adapters for the application's audit and authorization ports."""

from sqlalchemy import select

from app.modules.audit.persistence import AuditEvent
from app.modules.candidates.persistence import CandidateCase
from app.modules.identity.security import permissions_for
from app.modules.organization.persistence import Membership, Requisition


class SqlHireAudit:
    def __init__(self, session):
        self.session = session

    def hire_actor(self, tenant_id, case_id):
        return self.session.scalar(
            select(AuditEvent.actor_id)
            .where(
                AuditEvent.tenant_id == tenant_id,
                AuditEvent.aggregate_type == "candidate_case",
                AuditEvent.aggregate_id == case_id,
                AuditEvent.action == "candidate_case.stage_transitioned",
                AuditEvent.metadata_json["to_stage"].as_string() == "hired",
            )
            .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(1)
        )


class SqlRecipientAccess:
    def __init__(self, session):
        self.session = session

    def creator(self, tenant_id, case_id):
        return self.session.scalar(
            select(Requisition.created_by)
            .join(CandidateCase, CandidateCase.requisition_id == Requisition.id)
            .where(
                CandidateCase.id == case_id,
                CandidateCase.tenant_id == tenant_id,
                Requisition.tenant_id == tenant_id,
            )
        )

    def role(self, tenant_id, user_id):
        return self.session.scalar(
            select(Membership.role).where(
                Membership.tenant_id == tenant_id, Membership.user_id == user_id
            )
        )

    def is_member(self, tenant_id, user_id):
        return self.role(tenant_id, user_id) is not None

    def can_transition(self, tenant_id, user_id):
        return "candidate:transition" in permissions_for(self.role(tenant_id, user_id))
