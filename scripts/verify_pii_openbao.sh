#!/usr/bin/env bash
# Disposable local reproduction of the pii-openbao CI job.
set -euo pipefail
export PII_OPENBAO_TEST_PROJECT="${PII_OPENBAO_TEST_PROJECT:-duth212-$(date +%s)-$$}"
export PII_OPENBAO_COMPOSE_FILE=infra/openbao/compose.test.yml
export OPENBAO_PORT="${OPENBAO_PORT:-28200}"
export PII_OPENBAO_TEST_ADDR="http://127.0.0.1:${OPENBAO_PORT}"
export PII_OPENBAO_STRICT=1
# Compose interpolates the full extended file, including unrelated DB services.
# This ephemeral value is only for parsing; this stack starts no PostgreSQL.
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(openssl rand -hex 24)}"
compose=(docker compose -p "$PII_OPENBAO_TEST_PROJECT" -f "$PII_OPENBAO_COMPOSE_FILE")
trap '"${compose[@]}" down -v --remove-orphans' EXIT
"${compose[@]}" up -d openbao
"${compose[@]}" run --rm -T openbao-init
uv run python -m pytest -m pii_openbao --no-cov
