"""Backfill format v1 and enforce the audit chain contract.

Pause old application writers before this contract migration. PostgreSQL locks
the audit table through backfill + constraints to exclude unchained inserts.
The hash implementation is intentionally frozen here, independent of app code.
"""

import hashlib
import json
from datetime import UTC

import sqlalchemy as sa
from alembic import op

revision = "d70a002"
down_revision = "d70a001"
branch_labels = None
depends_on = None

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


def upgrade():
    connection = op.get_bind()
    if connection.dialect.name == "postgresql":
        connection.execute(sa.text("LOCK TABLE audit_events IN ACCESS EXCLUSIVE MODE"))
    metadata = sa.MetaData()
    events = sa.Table("audit_events", metadata, autoload_with=connection)
    heads = sa.Table("audit_chain_heads", metadata, autoload_with=connection)
    tenants = connection.execute(sa.select(events.c.tenant_id).distinct()).scalars().all()
    for tenant in tenants:
        previous = "0" * 64
        seq = 0
        records = connection.execute(
            sa.select(events)
            .where(events.c.tenant_id == tenant)
            .order_by(events.c.created_at, events.c.id)
        ).mappings()
        for seq, record in enumerate(records, 1):
            values = dict(record, seq=seq)
            timestamp = values["created_at"]
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=UTC)
            values["created_at"] = timestamp.astimezone(UTC).isoformat(timespec="microseconds")
            payload = json.dumps(
                [values[field] for field in FIELDS],
                sort_keys=True,
                ensure_ascii=True,
                separators=(",", ":"),
                allow_nan=False,
            )
            digest = hashlib.sha256((previous + payload).encode("utf-8")).hexdigest()
            connection.execute(
                sa.update(events)
                .where(events.c.id == record["id"])
                .values(seq=seq, prev_hash=previous, hash=digest)
            )
            previous = digest
        connection.execute(sa.delete(heads).where(heads.c.tenant_id == tenant))
        connection.execute(sa.insert(heads).values(tenant_id=tenant, seq=seq, hash=previous))
    with op.batch_alter_table("audit_events") as batch:
        batch.alter_column("seq", existing_type=sa.BigInteger(), nullable=False)
        batch.alter_column("prev_hash", existing_type=sa.String(64), nullable=False)
        batch.alter_column("hash", existing_type=sa.String(64), nullable=False)
        batch.create_unique_constraint("uq_audit_tenant_seq", ["tenant_id", "seq"])
        batch.create_check_constraint("ck_audit_seq_positive", "seq > 0")


def downgrade():
    with op.batch_alter_table("audit_events") as batch:
        batch.drop_constraint("ck_audit_seq_positive", type_="check")
        batch.drop_constraint("uq_audit_tenant_seq", type_="unique")
        batch.alter_column("seq", existing_type=sa.BigInteger(), nullable=True)
        batch.alter_column("prev_hash", existing_type=sa.String(64), nullable=True)
        batch.alter_column("hash", existing_type=sa.String(64), nullable=True)
