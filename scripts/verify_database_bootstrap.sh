#!/usr/bin/env bash
# Only a disposable PostgreSQL service container may be supplied.
set -euo pipefail
: "${POSTGRES_CONTAINER:?Disposable container required}"
: "${POSTGRES_APP_PASSWORD:?required}"
: "${POSTGRES_WORKER_PASSWORD:?required}"
: "${POSTGRES_MIGRATOR_PASSWORD:?required}"
# CI service containers cannot pass PostgreSQL command arguments; reload logging
# through the bootstrap administrator before any runtime connection is tested.
docker exec "$POSTGRES_CONTAINER" psql -X -U postgres -d talentflow -v ON_ERROR_STOP=1 \
  -c 'ALTER SYSTEM SET log_connections = on' -c 'SELECT pg_reload_conf()'
docker cp infra/postgres/. "$POSTGRES_CONTAINER:/duth210-bootstrap"
bootstrap() {
  docker exec --env PGUSER=postgres --env PGDATABASE="${1:-talentflow}" \
    --env POSTGRES_APP_PASSWORD --env POSTGRES_WORKER_PASSWORD --env POSTGRES_MIGRATOR_PASSWORD \
    "$POSTGRES_CONTAINER" sh /duth210-bootstrap/bootstrap-roles.sh
}
bootstrap
# Simulate attribute/membership drift before the second invocation.
docker exec "$POSTGRES_CONTAINER" psql -X -U postgres -d talentflow -v ON_ERROR_STOP=1 \
  -c 'ALTER ROLE talentflow_app BYPASSRLS CREATEDB CREATEROLE REPLICATION; GRANT talentflow_worker TO talentflow_app'
bootstrap
echo 'Bootstrap twice: PASS'
# Old volumes must fail without silently reassigning objects.
docker exec "$POSTGRES_CONTAINER" psql -X -U postgres -d talentflow -v ON_ERROR_STOP=1 -c 'CREATE DATABASE duth210_legacy_guard'
docker exec "$POSTGRES_CONTAINER" psql -X -U postgres -d duth210_legacy_guard -v ON_ERROR_STOP=1 -c 'CREATE TABLE public.legacy_object (id integer)'
set +e
result=$(bootstrap duth210_legacy_guard 2>&1)
code=$?
set -e
if [[ "$code" != 1 || "$result" != *'recreate the volume'* ]]; then
  echo "Legacy volume guard failed (exit $code)" >&2
  exit 1
fi
docker exec "$POSTGRES_CONTAINER" psql -X -U postgres -d talentflow -v ON_ERROR_STOP=1 -c 'DROP DATABASE duth210_legacy_guard'
echo 'Old volume guard exits 1: PASS'
