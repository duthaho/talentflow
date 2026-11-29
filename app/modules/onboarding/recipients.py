"""Public composition boundary for the onboarding recipient policy."""

from app.modules.onboarding.application.recipients import OnboardingRecipients
from app.modules.onboarding.infrastructure.recipients import SqlHireAudit, SqlRecipientAccess


def recipients_for(session) -> OnboardingRecipients:
    return OnboardingRecipients(SqlHireAudit(session), SqlRecipientAccess(session))
