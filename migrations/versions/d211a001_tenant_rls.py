"""Enforce tenant isolation and provide a narrow calendar token lookup."""

from alembic import op

revision = "d211a001"
down_revision = "d210a001"
branch_labels = None
depends_on = None

# Frozen migration inventory: future metadata must not change historical DDL.
TABLES = (
    "approval_decisions",
    "audit_chain_heads",
    "audit_events",
    "calendar_subscriptions",
    "candidate_attachments",
    "candidate_cases",
    "candidate_consents",
    "candidate_legal_holds",
    "idempotency_records",
    "inbox_messages",
    "interview_feedback",
    "interviews",
    "memberships",
    "notification_deliveries",
    "offers",
    "onboarding_erasure_tombstones",
    "onboarding_saga_steps",
    "onboarding_sagas",
    "onboarding_tasks",
    "outbox_events",
    "requisitions",
    "retention_policies",
    "webhook_deliveries",
    "webhook_delivery_attempts",
    "webhook_delivery_pauses",
    "webhook_endpoints",
    "webhook_events",
    "webhook_secrets",
    "webhook_subscriptions",
)


def _schema():
    connection = op.get_bind()
    return connection.dialect.identifier_preparer.quote_schema(
        connection.exec_driver_sql("SELECT current_schema()").scalar_one()
    )


def upgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    schema = _schema()
    op.execute(f"""CREATE FUNCTION {schema}.app_current_tenant() RETURNS text
        LANGUAGE sql STABLE PARALLEL SAFE
        AS $$ SELECT NULLIF(current_setting('app.tenant_id', true), '') $$""")
    for table in TABLES:
        op.execute(f"ALTER TABLE {schema}.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {schema}.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY tenant_isolation ON {schema}.{table}
            FOR ALL TO talentflow_app
            USING (tenant_id = {schema}.app_current_tenant())
            WITH CHECK (tenant_id = {schema}.app_current_tenant())""")
    op.execute(f"""CREATE FUNCTION {schema}.calendar_feed_tenant(p_token_hash text)
        RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp
        AS $$ SELECT s.tenant_id FROM {schema}.calendar_subscriptions s
        WHERE s.token_hash = p_token_hash AND s.revoked_at IS NULL
          AND s.expires_at > now() $$""")
    op.execute(f"REVOKE ALL ON FUNCTION {schema}.calendar_feed_tenant(text) FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION {schema}.calendar_feed_tenant(text) TO talentflow_app")


def downgrade():
    if op.get_bind().dialect.name != "postgresql":
        return
    schema = _schema()
    op.execute(f"DROP FUNCTION {schema}.calendar_feed_tenant(text)")
    for table in reversed(TABLES):
        op.execute(f"DROP POLICY tenant_isolation ON {schema}.{table}")
        op.execute(f"ALTER TABLE {schema}.{table} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {schema}.{table} DISABLE ROW LEVEL SECURITY")
    op.execute(f"DROP FUNCTION {schema}.app_current_tenant()")
