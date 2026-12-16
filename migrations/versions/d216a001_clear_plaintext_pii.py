"""Clear legacy PII values while retaining columns for the 68.3 rollback.

Deploy the ciphertext-only writers and verify the backfill before upgrading.
Downgrade cannot reconstruct erased plaintext; 68.3 reads ciphertext directly.
"""

from alembic import op

revision = "d216a001"
down_revision = "d214a001"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("UPDATE candidate_cases SET first_name = NULL, last_name = NULL, email = NULL")
    op.execute("UPDATE candidate_consents SET text = NULL")
    op.execute(
        "UPDATE idempotency_records SET body = NULL WHERE subject_id IS NOT NULL AND body_enc IS NOT NULL"
    )


def downgrade():
    # Data erasure is intentionally irreversible. Schema is unchanged and the
    # preceding release works with NULL legacy fields, so no restore is needed.
    pass
