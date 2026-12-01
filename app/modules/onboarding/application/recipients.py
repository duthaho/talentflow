"""Trusted recipient policy shared by enqueue and execution-time delivery."""

from typing import Protocol


class HireAudit(Protocol):
    def hire_actor(self, tenant_id: str, case_id: str) -> str | None: ...


class RecipientAccess(Protocol):
    def creator(self, tenant_id: str, case_id: str) -> str | None: ...
    def is_member(self, tenant_id: str, user_id: str) -> bool: ...
    def can_transition(self, tenant_id: str, user_id: str) -> bool: ...


class OnboardingRecipients:
    def __init__(self, audit: HireAudit, access: RecipientAccess):
        self.audit, self.access = audit, access

    def hire_actor(self, tenant_id: str, case_id: str) -> str | None:
        return self.audit.hire_actor(tenant_id, case_id)

    def resolve(self, tenant_id: str, case_id: str) -> set[str]:
        recipients = set()
        creator = self.access.creator(tenant_id, case_id)
        if creator and self.access.is_member(tenant_id, creator):
            recipients.add(creator)
        actor = self.hire_actor(tenant_id, case_id)
        if actor and self.access.can_transition(tenant_id, actor):
            recipients.add(actor)
        return recipients
