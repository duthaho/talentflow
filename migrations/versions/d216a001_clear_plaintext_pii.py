"""Clear legacy PII values while retaining columns for the 68.3 rollback.

Deploy the ciphertext-only writers and verify the backfill before upgrading.
Downgrade cannot reconstruct erased plaintext; 68.3 reads ciphertext directly.
"""

from alembic import op
from sqlalchemy import text

revision = "d216a001"
down_revision = "d214a001"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    cases = connection.scalar(
        text("""
        SELECT count(*) FROM candidate_cases
        WHERE anonymized_at IS NULL AND (
            (first_name IS NOT NULL AND first_name_enc IS NULL)
            OR (last_name IS NOT NULL AND last_name_enc IS NULL)
            OR (email IS NOT NULL AND email_enc IS NULL)
        )
    """)
    )
    consents = connection.scalar(
        text("""
        SELECT count(*) FROM candidate_consents AS consent
        JOIN candidate_cases AS candidate ON candidate.id = consent.candidate_case_id
        WHERE candidate.anonymized_at IS NULL
          AND consent.text IS NOT NULL AND consent.text_enc IS NULL
    """)
    )
    if cases or consents:
        raise RuntimeError(
            "Cannot clear plaintext PII: incomplete live rows "
            f"(candidate_cases={cases}, candidate_consents={consents})"
        )
    op.execute("UPDATE candidate_cases SET first_name = NULL, last_name = NULL, email = NULL")
    op.execute("UPDATE candidate_consents SET text = NULL")
    op.execute(
        "UPDATE idempotency_records SET body = NULL WHERE subject_id IS NOT NULL AND body_enc IS NOT NULL"
    )


def downgrade():
    # Data erasure is intentionally irreversible. Schema is unchanged and the
    # preceding release works with NULL legacy fields, so no restore is needed.
    pass
