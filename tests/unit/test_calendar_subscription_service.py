from unittest.mock import Mock

import pytest

from app.modules.calendar.application.calendar_subscription import (
    CalendarScope,
    CalendarSubscriptionForbiddenError,
    CalendarSubscriptionLimitError,
    CalendarSubscriptionService,
)


class SpyRepository:
    def __init__(self) -> None:
        self.calls = 0

    def lock_interviewer(self, **_: object) -> bool:
        self.calls += 1
        return True


def test_self_scope_rejects_foreign_create_before_repository_access() -> None:
    repository = SpyRepository()
    service = CalendarSubscriptionService(repository, lifetime_days=30)  # type: ignore[arg-type]

    with pytest.raises(CalendarSubscriptionForbiddenError):
        service.create(
            tenant_id="tenant-1",
            interviewer_id="interviewer-2",
            actor_id="interviewer-1",
            scope=CalendarScope.SELF,
        )

    assert repository.calls == 0


def test_quota_is_checked_under_interviewer_lock_before_any_writes():
    repository = Mock()
    repository.lock_interviewer.return_value = True
    repository.list_active.return_value = [object()]
    service = CalendarSubscriptionService(repository, lifetime_days=30, max_active_links=1)

    with pytest.raises(CalendarSubscriptionLimitError):
        service.create(
            tenant_id="tenant-1",
            interviewer_id=None,
            actor_id="interviewer-1",
            scope=CalendarScope.SELF,
        )

    assert [call[0] for call in repository.mock_calls] == ["lock_interviewer", "list_active"]
    repository.add.assert_not_called()
    repository.audit.assert_not_called()
    repository.commit.assert_not_called()


@pytest.mark.parametrize("scope", [None, "self"])
def test_service_fails_closed_for_unknown_scope(scope: object) -> None:
    repository = SpyRepository()
    service = CalendarSubscriptionService(repository, lifetime_days=30)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        service.create(
            tenant_id="tenant-1",
            interviewer_id=None,
            actor_id="interviewer-1",
            scope=scope,  # type: ignore[arg-type]
        )

    assert repository.calls == 0


@pytest.mark.parametrize("method", ["revoke", "list"])
@pytest.mark.parametrize("scope", [None, "self"])
def test_revoke_and_list_fail_closed_for_unknown_scope(method: str, scope: object) -> None:
    repository = SpyRepository()
    service = CalendarSubscriptionService(repository, lifetime_days=30)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        if method == "revoke":
            service.revoke(
                subscription_id="subscription-1",
                tenant_id="tenant-1",
                actor_id="interviewer-1",
                scope=scope,  # type: ignore[arg-type]
            )
        else:
            service.list_active(
                tenant_id="tenant-1",
                interviewer_id="interviewer-1",
                actor_id="interviewer-1",
                scope=scope,  # type: ignore[arg-type]
            )

    assert repository.calls == 0


def test_self_list_rejects_foreign_id_before_repository_access() -> None:
    repository = SpyRepository()
    service = CalendarSubscriptionService(repository, lifetime_days=30)  # type: ignore[arg-type]

    with pytest.raises(CalendarSubscriptionForbiddenError):
        service.list_active(
            tenant_id="tenant-1",
            interviewer_id="interviewer-2",
            actor_id="interviewer-1",
            scope=CalendarScope.SELF,
        )

    assert repository.calls == 0
