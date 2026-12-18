"""Bounded cleanup of calendar capabilities, with transactional audit evidence."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.modules.audit.persistence import append_audit
from app.modules.calendar.persistence import CalendarSubscription


def purge_calendar_subscriptions(session: Session, *, batch_size: int, retention_days: int) -> int:
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    # A revoked capability became inactive at the earlier of expiry and revocation.
    rows = list(
        session.scalars(
            select(CalendarSubscription)
            .where(
                or_(
                    CalendarSubscription.expires_at < cutoff,
                    CalendarSubscription.revoked_at < cutoff,
                )
            )
            .order_by(CalendarSubscription.id)
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
    )
    for row in rows:
        append_audit(
            session,
            tenant_id=row.tenant_id,
            actor_id="system:retention",
            action="calendar_subscription.purged",
            aggregate_type="calendar_subscription",
            aggregate_id=row.id,
            correlation_id=row.id,
            metadata_json={},
        )
        session.delete(row)
    session.commit()
    return len(rows)
