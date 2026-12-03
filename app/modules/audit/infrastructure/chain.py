"""Transactional audit appends and format v1 verification (ADR 013)."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import insert, select, text, update

from app.modules.audit.infrastructure.models import AuditChainHead, AuditEvent

GENESIS = "0" * 64
FIELDS = (
    "id",
    "tenant_id",
    "seq",
    "actor_id",
    "action",
    "aggregate_type",
    "aggregate_id",
    "correlation_id",
    "metadata_json",
    "created_at",
)


def row_hash(row):
    """Hash lowercase ASCII previous digest + UTF-8 compact JSON ordered array."""
    values = [getattr(row, field) for field in FIELDS]
    timestamp = values[-1]
    if timestamp.tzinfo is None:
        timestamp = timestamp.replace(tzinfo=UTC)
    values[-1] = timestamp.astimezone(UTC).isoformat(timespec="microseconds")
    payload = json.dumps(
        values, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
    )
    return hashlib.sha256((row.prev_hash + payload).encode("utf-8")).hexdigest()


def append_audit(session, **values):
    """Append in the caller's transaction; never commit or flush unrelated state.

    PostgreSQL serializes the first insert as well as existing heads. Head writes
    use Core SQL so subsequent appends see them even with autoflush disabled.
    The caller must have flushed a newly created tenant before appending.
    """
    tenant = values["tenant_id"]
    table = AuditChainHead.__table__
    with session.no_autoflush:
        if session.get_bind().dialect.name == "postgresql":
            session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": "audit-chain:" + tenant},
            )
        head = session.execute(select(table).where(table.c.tenant_id == tenant)).first()
        values.setdefault("id", str(uuid4()))
        values.setdefault("created_at", datetime.now(UTC))
        values.setdefault("metadata_json", {})
        row = AuditEvent(
            **values,
            seq=head.seq + 1 if head else 1,
            prev_hash=head.hash if head else GENESIS,
        )
        row.hash = row_hash(row)
        if head:
            session.execute(
                update(table).where(table.c.tenant_id == tenant).values(seq=row.seq, hash=row.hash)
            )
        else:
            session.execute(insert(table).values(tenant_id=tenant, seq=row.seq, hash=row.hash))
        session.add(row)
    return row


def verify_tenant(session, tenant):
    """Return the first bad sequence and category, or None. Read one snapshot."""
    expected, previous = 1, GENESIS
    rows = session.scalars(
        select(AuditEvent).where(AuditEvent.tenant_id == tenant).order_by(AuditEvent.seq)
    )
    for row in rows:
        if row.seq != expected:
            return expected, "deleted (sequence gap)"
        if row.prev_hash != previous:
            return expected, "deleted or relinked (previous hash mismatch)"
        if row.hash != row_hash(row):
            return expected, "modified"
        previous, expected = row.hash, expected + 1
    head = session.execute(
        select(AuditChainHead.__table__).where(AuditChainHead.tenant_id == tenant)
    ).first()
    if head is None:
        return (expected, "modified (missing chain head)") if expected > 1 else None
    if head.seq >= expected:
        return expected, "truncated at the head"
    if head.seq != expected - 1 or head.hash != previous:
        return expected - 1, "modified (chain head mismatch)"
    return None
