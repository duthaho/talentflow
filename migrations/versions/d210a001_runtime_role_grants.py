"""Grant runtime DML without DDL or RLS-ignoring TRUNCATE privileges.

Cluster roles are provisioned separately by infra/postgres/bootstrap-roles.sql.
Only the migrator owns objects and runs this migration.
"""

from alembic import op

revision = "d210a001"
down_revision = "d70a002"
branch_labels = None
depends_on = None


def upgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    # current_schema permits isolated migration fixtures; deployment uses public.
    schema = op.get_bind().dialect.identifier_preparer.quote_schema(
        op.get_bind().exec_driver_sql("SELECT current_schema()").scalar_one()
    )
    for role in ("talentflow_app", "talentflow_worker"):
        op.execute(f"GRANT USAGE ON SCHEMA {schema} TO {role}")
        op.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA {schema} FROM {role}")
        op.execute(
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} TO {role}"
        )
        op.execute(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {schema} TO {role}")
        op.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE talentflow_migrator IN SCHEMA {schema} GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {role}"
        )
        op.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE talentflow_migrator IN SCHEMA {schema} GRANT USAGE ON SEQUENCES TO {role}"
        )
        op.execute(f"REVOKE ALL ON {schema}.alembic_version FROM {role}")


def downgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    schema = op.get_bind().dialect.identifier_preparer.quote_schema(
        op.get_bind().exec_driver_sql("SELECT current_schema()").scalar_one()
    )
    for role in ("talentflow_app", "talentflow_worker"):
        op.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE talentflow_migrator IN SCHEMA {schema} REVOKE SELECT, INSERT, UPDATE, DELETE ON TABLES FROM {role}"
        )
        op.execute(
            f"ALTER DEFAULT PRIVILEGES FOR ROLE talentflow_migrator IN SCHEMA {schema} REVOKE USAGE ON SEQUENCES FROM {role}"
        )
        op.execute(
            f"REVOKE SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA {schema} FROM {role}"
        )
        op.execute(f"REVOKE USAGE ON ALL SEQUENCES IN SCHEMA {schema} FROM {role}")
        op.execute(f"REVOKE USAGE ON SCHEMA {schema} FROM {role}")
