#!/usr/bin/env bash
# Disposable local reproduction of the pii-openbao CI job.
set -euo pipefail
export PII_OPENBAO_TEST_PROJECT="${PII_OPENBAO_TEST_PROJECT:-duth212-$(date +%s)-$$}"
export PII_OPENBAO_COMPOSE_FILE=infra/openbao/compose.test.yml
export OPENBAO_PORT="${OPENBAO_PORT:-28200}"
export PII_OPENBAO_TEST_ADDR="http://127.0.0.1:${OPENBAO_PORT}"
export PII_OPENBAO_STRICT=1
# Ephemeral credentials belong only to this disposable stack.
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(openssl rand -hex 24)}"
export POSTGRES_PORT="${POSTGRES_PORT:-25433}"
export POSTGRES_APP_PASSWORD="$(openssl rand -hex 24)"
export POSTGRES_WORKER_PASSWORD="$(openssl rand -hex 24)"
export POSTGRES_MIGRATOR_PASSWORD="$(openssl rand -hex 24)"
export DATABASE_URL="postgresql+psycopg://talentflow_app:${POSTGRES_APP_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/talentflow"
export WORKER_DATABASE_URL="postgresql+psycopg://talentflow_worker:${POSTGRES_WORKER_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/talentflow"
export MIGRATION_DATABASE_URL="postgresql+psycopg://talentflow_migrator:${POSTGRES_MIGRATOR_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/talentflow"
compose=(docker compose -p "$PII_OPENBAO_TEST_PROJECT" -f "$PII_OPENBAO_COMPOSE_FILE")
trap '"${compose[@]}" down -v --remove-orphans' EXIT
"${compose[@]}" up -d openbao postgres
"${compose[@]}" run --rm -T openbao-init
"${compose[@]}" run --rm -T db-bootstrap
uv run --python 3.13 alembic upgrade head
uv run --python 3.13 python -m pytest -m pii_openbao --no-cov

# Keep existing tenant/RLS and role-grant proofs green with the expanded schema.
uv run --python 3.13 python -m pytest tests/integration/test_tenant_rls.py tests/integration/test_postgres_role_grants.py --no-cov
