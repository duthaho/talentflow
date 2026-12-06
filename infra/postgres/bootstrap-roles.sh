#!/bin/sh
set -eu
: "${POSTGRES_APP_PASSWORD:?required}"
: "${POSTGRES_WORKER_PASSWORD:?required}"
: "${POSTGRES_MIGRATOR_PASSWORD:?required}"
# Never echo credentials or enable shell tracing. psql must not log password SQL.
export PGOPTIONS="${PGOPTIONS:-} -c log_statement=none -c log_min_error_statement=panic -c log_min_duration_statement=-1"
if ! psql -X -q -v ON_ERROR_STOP=1 -c 'SELECT 1' >/dev/null 2>&1; then
    echo 'Bootstrap login failed: for a legacy local database, recreate the volume (docker compose down -v), then up and seed. Back up local data first.' >&2
    exit 1
fi
if psql -X -q -v ON_ERROR_STOP=1 -f "$(dirname "$0")/bootstrap-roles.sql"; then
    exit 0
else
    exit 1
fi
