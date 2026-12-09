"""Expand candidate PII storage without changing legacy readers or uniqueness."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "d68a001"
down_revision = "d211a002"
branch_labels = None
depends_on = None


def upgrade():
    postgres = op.get_bind().dialect.name == "postgresql"
    with op.batch_alter_table("candidate_cases") as batch:
        for name in ("first_name_enc", "last_name_enc", "email_enc", "email_bidx"):
            batch.add_column(sa.Column(name, sa.LargeBinary(), nullable=True))
        batch.add_column(
            sa.Column(
                "name_tokens_bidx",
                postgresql.ARRAY(sa.LargeBinary()) if postgres else sa.JSON(),
                nullable=True,
            )
        )
        batch.create_unique_constraint("uq_candidate_case_id_tenant", ["id", "tenant_id"])
        batch.create_unique_constraint(
            "uq_candidate_case_tenant_email_bidx", ["tenant_id", "email_bidx"]
        )
        batch.create_index(
            "ix_candidate_cases_name_tokens_bidx", ["name_tokens_bidx"], postgresql_using="gin"
        )
        for name, size in (("first_name", 100), ("last_name", 100), ("email", 320)):
            batch.alter_column(name, existing_type=sa.String(size), nullable=True)
    op.add_column("candidate_consents", sa.Column("text_enc", sa.LargeBinary(), nullable=True))
    op.add_column("idempotency_records", sa.Column("subject_id", sa.String(36), nullable=True))
    op.add_column("idempotency_records", sa.Column("body_enc", sa.LargeBinary(), nullable=True))
    op.create_index("ix_idempotency_records_subject_id", "idempotency_records", ["subject_id"])
    op.create_table(
        "candidate_data_keys",
        sa.Column("candidate_case_id", sa.String(36), primary_key=True),
        sa.Column("tenant_id", sa.String(36), nullable=False),
        sa.Column("wrapped_dek", sa.Text(), nullable=False),
        sa.Column("kek_version", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["candidate_case_id", "tenant_id"],
            ["candidate_cases.id", "candidate_cases.tenant_id"],
            ondelete="CASCADE",
            name="fk_candidate_data_key_case_tenant",
        ),
    )
    op.create_index("ix_candidate_data_keys_tenant_id", "candidate_data_keys", ["tenant_id"])
    if not postgres:
        return
    connection = op.get_bind()
    schema = connection.dialect.identifier_preparer.quote_schema(
        connection.exec_driver_sql("SELECT current_schema()").scalar_one()
    )
    op.execute(f"ALTER TABLE {schema}.candidate_data_keys ENABLE ROW LEVEL SECURITY")
    op.execute(f"ALTER TABLE {schema}.candidate_data_keys FORCE ROW LEVEL SECURITY")
    op.execute(f"""CREATE POLICY tenant_isolation ON {schema}.candidate_data_keys
        FOR ALL TO talentflow_app
        USING (tenant_id = {schema}.app_current_tenant())
        WITH CHECK (tenant_id = {schema}.app_current_tenant())""")
    for role in ("talentflow_app", "talentflow_worker"):
        op.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON {schema}.candidate_data_keys TO {role}"
        )


def downgrade():
    # Refuse rather than fabricate plaintext if a later deployment has NULLed it.
    with op.batch_alter_table("candidate_cases") as batch:
        for name, size in (("first_name", 100), ("last_name", 100), ("email", 320)):
            batch.alter_column(name, existing_type=sa.String(size), nullable=False)
    op.drop_table("candidate_data_keys")
    op.drop_index("ix_idempotency_records_subject_id", table_name="idempotency_records")
    for name in ("body_enc", "subject_id"):
        op.drop_column("idempotency_records", name)
    op.drop_column("candidate_consents", "text_enc")
    with op.batch_alter_table("candidate_cases") as batch:
        batch.drop_index("ix_candidate_cases_name_tokens_bidx")
        batch.drop_constraint("uq_candidate_case_tenant_email_bidx", type_="unique")
        batch.drop_constraint("uq_candidate_case_id_tenant", type_="unique")
        for name in (
            "name_tokens_bidx",
            "email_bidx",
            "email_enc",
            "last_name_enc",
            "first_name_enc",
        ):
            batch.drop_column(name)
