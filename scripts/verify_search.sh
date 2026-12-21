#!/usr/bin/env bash
# Disposable acceptance only. Uses the same images, bootstrap and migrations as local Compose.
set -euo pipefail
ac4_repeats="${DUTH66_TEST_AC4_REPEATS:-0}"
if [[ ! "$ac4_repeats" =~ ^(0|[1-9][0-9]?)$ ]]; then
  echo 'DUTH66_TEST_AC4_REPEATS must be an integer from 0 to 99' >&2
  exit 2
fi
project="${COMPOSE_PROJECT_NAME:-duth272-search-$$}"
compose=(docker compose -p "$project" -f infra/search/compose.test.yml)
mkdir -p output/search
cleanup() {
  result=$?
  if [[ "$result" != 0 ]]; then
    "${compose[@]}" ps --all > output/search/compose-status.txt
    "${compose[@]}" logs --no-color > output/search/compose.log
  fi
  "${compose[@]}" down -v --remove-orphans
  exit "$result"
}
trap cleanup EXIT
export POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-$(openssl rand -hex 24)}"
export POSTGRES_APP_PASSWORD="$(openssl rand -hex 24)"
export POSTGRES_WORKER_PASSWORD="$(openssl rand -hex 24)"
export POSTGRES_MIGRATOR_PASSWORD="$(openssl rand -hex 24)"
export POSTGRES_PORT="${POSTGRES_PORT:-29472}"
export OPENSEARCH_PORT="${OPENSEARCH_PORT:-29473}"
export RABBITMQ_PORT="${RABBITMQ_PORT:-29474}"
export RABBITMQ_MANAGEMENT_PORT="${RABBITMQ_MANAGEMENT_PORT:-29475}"
export OPENBAO_PORT="${OPENBAO_PORT:-29476}"
"${compose[@]}" up -d --wait --wait-timeout 240 postgres rabbitmq opensearch
export DUTH66_TEST_OPENSEARCH_CONTAINER
DUTH66_TEST_OPENSEARCH_CONTAINER="$("${compose[@]}" ps -q opensearch)"
"${compose[@]}" up -d openbao
"${compose[@]}" run --rm -T openbao-init
"${compose[@]}" run --rm -T db-bootstrap
export DATABASE_URL="postgresql+psycopg://talentflow_app:${POSTGRES_APP_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/talentflow"
export MIGRATION_DATABASE_URL="postgresql+psycopg://talentflow_migrator:${POSTGRES_MIGRATOR_PASSWORD}@127.0.0.1:${POSTGRES_PORT}/talentflow"
export DUTH66_TEST_POSTGRES_URL="$DATABASE_URL"
export DUTH66_TEST_OPENSEARCH_URL="http://127.0.0.1:${OPENSEARCH_PORT}"
export DUTH66_TEST_RABBITMQ_URL="amqp://talentflow:talentflow@127.0.0.1:${RABBITMQ_PORT}/%2Ftalentflow"
export DUTH66_TEST_STRICT=1
uv run --python 3.13 alembic upgrade head
uv run --python 3.13 python -m pytest tests/integration/test_search_projection.py tests/integration/test_search_api_real.py tests/integration/test_candidate_search_api.py tests/unit/test_search_projector.py tests/unit/test_candidate_search_query.py tests/architecture --no-cov -rA --junitxml=output/search/results.xml
for ((round=1; round<=ac4_repeats; round++)); do
  echo "AC4 repetition ${round}/${ac4_repeats}: both tenant orders, update and erasure"
  uv run --python 3.13 python -m pytest tests/integration/test_search_projection.py \
    -k barrier_rebuild_races_and_concurrent_reader --no-cov \
    --junitxml="output/search/ac4-repeat-${round}.xml"
done
