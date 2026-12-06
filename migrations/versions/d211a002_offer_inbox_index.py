"""Bound inbox reads by tenant/status and satisfy cursor ordering before LIMIT."""

from alembic import op

revision = "d211a002"
down_revision = "d211a001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("ix_offers_tenant_status_id", "offers", ["tenant_id", "status", "id"])


def downgrade():
    op.drop_index("ix_offers_tenant_status_id", table_name="offers")
