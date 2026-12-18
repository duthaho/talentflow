from datetime import UTC, datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.modules.audit.persistence import append_audit
from app.modules.calendar.application.calendar_subscription import (
    CalendarEvent,
    CalendarSubscription,
)
from app.modules.calendar.persistence import CalendarSubscription as CalendarSubscriptionRecord
from app.modules.interviews.persistence import Interview
from app.modules.organization.persistence import Membership


class SqlAlchemyCalendarRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def feed_tenant(self, token_hash: str) -> str | None:
        if self._session.get_bind().dialect.name == "postgresql":
            return self._session.scalar(
                text("SELECT public.calendar_feed_tenant(:token_hash)"), {"token_hash": token_hash}
            )
        row = self.get_active_by_token_hash(token_hash=token_hash, now=datetime.now(UTC))
        return row.tenant_id if row else None

    def lock_interviewer(self, *, tenant_id: str, interviewer_id: str) -> bool:
        # Serialize creators even when this interviewer has no subscriptions yet.
        # The lock lives through the count, insert and audit until commit/rollback.
        return (
            self._session.scalar(
                select(Membership.user_id)
                .where(
                    Membership.tenant_id == tenant_id,
                    Membership.user_id == interviewer_id,
                    Membership.role == "interviewer",
                )
                .with_for_update()
            )
            is not None
        )

    def add(self, subscription: CalendarSubscription) -> None:
        self._session.add(
            CalendarSubscriptionRecord(
                id=subscription.id,
                tenant_id=subscription.tenant_id,
                interviewer_id=subscription.interviewer_id,
                token_hash=subscription.token_hash,
                created_by=subscription.created_by,
                created_at=subscription.created_at,
                expires_at=subscription.expires_at,
            )
        )

    def get_owned(
        self, *, subscription_id: str, tenant_id: str, interviewer_id: str | None
    ) -> CalendarSubscription | None:
        conditions = [
            CalendarSubscriptionRecord.id == subscription_id,
            CalendarSubscriptionRecord.tenant_id == tenant_id,
            CalendarSubscriptionRecord.revoked_at.is_(None),
        ]
        if interviewer_id is not None:
            conditions.append(CalendarSubscriptionRecord.interviewer_id == interviewer_id)
        row = self._session.scalar(select(CalendarSubscriptionRecord).where(*conditions))
        return _subscription(row) if row else None

    def list_active(
        self, *, tenant_id: str, interviewer_id: str, now: datetime
    ) -> list[CalendarSubscription]:
        rows = self._session.scalars(
            select(CalendarSubscriptionRecord)
            .where(
                CalendarSubscriptionRecord.tenant_id == tenant_id,
                CalendarSubscriptionRecord.interviewer_id == interviewer_id,
                CalendarSubscriptionRecord.revoked_at.is_(None),
                CalendarSubscriptionRecord.expires_at > now,
            )
            .order_by(
                CalendarSubscriptionRecord.created_at.desc(), CalendarSubscriptionRecord.id.desc()
            )
        )
        return [_subscription(row) for row in rows]

    def revoke(self, subscription: CalendarSubscription) -> None:
        row = self._session.get(CalendarSubscriptionRecord, subscription.id)
        if row is not None:
            row.revoked_at = datetime.now(UTC)

    def get_active_by_token_hash(self, *, token_hash: str, now) -> CalendarSubscription | None:
        row = self._session.scalar(
            select(CalendarSubscriptionRecord)
            .join(
                Membership,
                (Membership.tenant_id == CalendarSubscriptionRecord.tenant_id)
                & (Membership.user_id == CalendarSubscriptionRecord.interviewer_id)
                & (Membership.role == "interviewer"),
            )
            .where(
                CalendarSubscriptionRecord.token_hash == token_hash,
                CalendarSubscriptionRecord.revoked_at.is_(None),
                CalendarSubscriptionRecord.expires_at > now,
            )
        )
        return _subscription(row) if row else None

    def events_for_interviewer(self, *, tenant_id: str, interviewer_id: str) -> list[CalendarEvent]:
        rows = self._session.scalars(
            select(Interview)
            .where(Interview.tenant_id == tenant_id, Interview.interviewer_id == interviewer_id)
            .order_by(Interview.scheduled_at)
        )
        return [CalendarEvent(id=row.id, scheduled_at=_utc(row.scheduled_at)) for row in rows]

    def audit(
        self,
        *,
        tenant_id: str,
        actor_id: str,
        action: str,
        aggregate_id: str,
        metadata: dict[str, object],
    ) -> None:
        append_audit(
            self._session,
            tenant_id=tenant_id,
            actor_id=actor_id,
            action=action,
            aggregate_type="calendar_subscription",
            aggregate_id=aggregate_id,
            correlation_id=aggregate_id,
            metadata_json=metadata,
        )

    def commit(self) -> None:
        self._session.commit()


def _subscription(row: CalendarSubscriptionRecord) -> CalendarSubscription:
    return CalendarSubscription(
        id=row.id,
        tenant_id=row.tenant_id,
        interviewer_id=row.interviewer_id,
        token_hash=row.token_hash,
        created_by=row.created_by,
        created_at=_utc(row.created_at),
        expires_at=_utc(row.expires_at),
    )


def _utc(value):
    return value if value.tzinfo else value.replace(tzinfo=UTC)
