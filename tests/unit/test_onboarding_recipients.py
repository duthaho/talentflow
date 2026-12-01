"""Recipient policy can be exercised through ports without a framework or ORM."""

import pytest

from app.modules.onboarding.application.recipients import OnboardingRecipients


@pytest.mark.parametrize(
    "actor,creator,members,permitted,expected",
    [
        ("actor", "creator", {"actor", "creator"}, {"actor"}, {"actor", "creator"}),
        (None, "creator", {"creator"}, set(), {"creator"}),
        ("actor", "creator", {"actor", "creator"}, set(), {"creator"}),
        ("actor", "creator", {"actor"}, set(), set()),
        ("actor", "actor", {"actor"}, {"actor"}, {"actor"}),
        ("actor", "actor", {"actor"}, set(), {"actor"}),
        (None, None, set(), set(), set()),
    ],
)
def test_recipients_follow_trusted_actor_and_independent_creator_role(
    actor, creator, members, permitted, expected
):
    class Audit:
        def hire_actor(self, tenant_id, case_id):
            assert (tenant_id, case_id) == ("tenant", "case")
            return actor

    class Access:
        def creator(self, tenant_id, case_id):
            assert (tenant_id, case_id) == ("tenant", "case")
            return creator

        def is_member(self, tenant_id, user_id):
            assert tenant_id == "tenant"
            return user_id in members

        def can_transition(self, tenant_id, user_id):
            assert tenant_id == "tenant"
            return user_id in members and user_id in permitted

    policy = OnboardingRecipients(Audit(), Access())
    assert policy.resolve("tenant", "case") == expected
