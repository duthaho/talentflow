"""Drop legacy PII only after the ciphertext-only release is stable.

Irreversible contract: rollback requires a coordinated backup restore.
"""

import sqlalchemy as sa
from alembic import op

revision = "d68a002"
down_revision = "d216a001"
branch_labels = None
depends_on = None

PII_PRESENT = """anonymized_at IS NOT NULL OR (
    first_name_enc IS NOT NULL AND last_name_enc IS NOT NULL
    AND email_enc IS NOT NULL AND email_bidx IS NOT NULL
    AND name_tokens_bidx IS NOT NULL
)"""


def _contains_pii(value):
    if isinstance(value, dict):
        return any(
            (key in {"first_name", "last_name", "email"} and item is not None)
            or _contains_pii(item)
            for key, item in value.items()
        )
    if isinstance(value, list):
        return any(_contains_pii(item) for item in value)
    return False


def upgrade():
    connection = op.get_bind()
    postgres = connection.dialect.name == "postgresql"
    if postgres:
        # Keep guard and DDL in one transaction; no writer can invalidate the
        # proof between counting and dropping (including consent/replay writes).
        op.execute(
            "LOCK TABLE candidate_cases, candidate_data_keys, candidate_consents, "
            "idempotency_records IN ACCESS EXCLUSIVE MODE"
        )
    cases = connection.scalar(
        sa.text("""
        SELECT count(*) FROM candidate_cases AS candidate
        WHERE anonymized_at IS NULL AND (
            first_name_enc IS NULL OR last_name_enc IS NULL OR email_enc IS NULL
            OR email_bidx IS NULL OR name_tokens_bidx IS NULL
            OR NOT EXISTS (
                SELECT 1 FROM candidate_data_keys AS key
                WHERE key.candidate_case_id = candidate.id AND key.tenant_id = candidate.tenant_id
            )
        )
    """)
    )
    consents = connection.scalar(
        sa.text("""
        SELECT count(*) FROM candidate_consents AS consent
        JOIN candidate_cases AS candidate ON candidate.id = consent.candidate_case_id
        WHERE candidate.anonymized_at IS NULL AND consent.text_enc IS NULL
    """)
    )
    records = sa.table(
        "idempotency_records", sa.column("body", sa.JSON), sa.column("subject_id", sa.String)
    )
    bodies = sum(
        1
        for body, subject in connection.execute(
            sa.select(records.c.body, records.c.subject_id).where(records.c.body.is_not(None))
        ).yield_per(100)
        if body is not None and (subject is not None or _contains_pii(body))
    )
    if cases or consents or bodies:
        raise RuntimeError(
            "Cannot contract candidate PII: incomplete live rows or plaintext replay bodies "
            f"(candidate_cases={cases}, candidate_consents={consents}, idempotency_records={bodies})"
        )
    with op.batch_alter_table("candidate_cases") as batch:
        for column in ("first_name", "last_name", "email"):
            batch.drop_column(column)
    with op.batch_alter_table("candidate_consents") as batch:
        batch.drop_column("text")
    if postgres:
        op.execute(
            "ALTER TABLE candidate_cases ADD CONSTRAINT ck_candidate_cases_pii_present "
            f"CHECK ({PII_PRESENT}) NOT VALID"
        )
        op.execute("ALTER TABLE candidate_cases VALIDATE CONSTRAINT ck_candidate_cases_pii_present")
    else:
        with op.batch_alter_table("candidate_cases") as batch:
            batch.create_check_constraint("ck_candidate_cases_pii_present", PII_PRESENT)


def downgrade():
    raise RuntimeError(
        "d68a002 is irreversible: restore the pre-contract database backup and compatible "
        "OpenBao state; see docs/runbooks/pii-contract.md"
    )
