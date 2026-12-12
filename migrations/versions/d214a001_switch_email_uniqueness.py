"""Use the blind index as the sole email uniqueness constraint.

Plaintext columns remain for rollback until DUTH-216/217.
"""

from alembic import op

revision = "d214a001"
down_revision = "d68a001"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("candidate_cases") as batch:
        batch.drop_constraint("uq_candidate_case_tenant_email", type_="unique")


def downgrade():
    with op.batch_alter_table("candidate_cases") as batch:
        batch.create_unique_constraint("uq_candidate_case_tenant_email", ["tenant_id", "email"])
