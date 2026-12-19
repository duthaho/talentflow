# Candidate search projection operations

Use only the intended environment's Compose project. For a disposable acceptance
stack run `bash scripts/verify_search.sh`: it bootstraps migrated non-bypass roles,
RabbitMQ, OpenSearch and the existing OpenBao fixture, runs acceptance, and removes
only its own containers/volumes. Opt-ins: `DUTH66_TEST_OPENSEARCH_URL`,
`DUTH66_TEST_POSTGRES_URL`, `DUTH66_TEST_RABBITMQ_URL`; `DUTH66_TEST_STRICT=1` rejects
missing services/skips. `MIGRATION_DATABASE_URL` must point to the disposable DB.

For the AC4 determinism check, run
`DUTH66_TEST_AC4_REPEATS=20 bash scripts/verify_search.sh`. After the full acceptance
suite this runs 20 consecutive AC4 rounds (80 cases), covering the target tenant
both first and last in sort order, with update and erasure races. The barrier
holds the target case's document inside its tenant snapshot. Real OpenSearch
responses must prove a stale create conflicts (409), or succeeds (201) and is
then removed by reconciliation. Per-round JUnit reports are kept in
`output/search/ac4-repeat-*.xml`. The default repeat count is zero; valid values
are 0–99. The standard CI acceptance still covers all four AC4 cases once.

## Start, inspect and rebuild

`docker compose up -d search-worker` starts the projector and dependencies. First
start automatically builds the index before consuming. Search uses APP database
credentials; never give this worker a bypass URL or OpenBao credentials.

```sh
docker compose logs --tail=100 search-worker
docker compose exec -T search-worker python -c "import urllib.request; print(urllib.request.urlopen('http://localhost:8006/metrics').read().decode())"
docker compose run --rm search-worker rebuild
```

The live worker continues throughout rebuild. Readers keep using `candidates`.
A failed rebuild leaves the read alias alone; a subsequent rebuild removes its
orphan index and starts again. `search-rebuild` prevents overlapping rebuild or
rollback commands. A second live projector fails on the `search-projector` lock.

## Rollback

```sh
docker compose run --rm search-worker rollback
```

This atomically switches `candidates` to `candidates-previous`, while retaining the
current index as previous. Both remain in `candidates-sync`, so erasures and live
updates reach both. Rollback fails if there is no retained index. Never manually
point the read alias at an orphan: it may have missed erasures. Never edit mappings
in place; rebuild for mapping changes.

## OpenSearch outage and replay

Restore OpenSearch, then inspect the Search projection row in the messaging
dashboard: lag p50/p95, search queue/DLQ, outcomes and stale hits. Readiness of the
main API does not depend on this service; the search API added by DUTH-273 returns
a fixed-detail 503 during outages. Events use the ADR 006 retry/DLQ paths; retries
are confirmed before source acknowledgement. If retry publication fails the
source delivery is requeued. A recovered service eventually re-reads current state.

After fixing the outage or invalid producer, inspect poison envelopes against
`docs/events/asyncapi.yaml`; do not blindly redrive invalid data. Then run
`docker compose run --rm search-worker replay`. This redrives at most 100 messages
from `search.dlq` to `search.events`, preserving bodies/properties and removing
retry/failure headers. Each source message is acknowledged only after a confirmed
publish; failed publication requeues it. Repeat explicitly for larger queues. Confirm
queue depth falls and successful consumer outcomes increase. For old/uncertain
history, rebuild instead: current Postgres state wins and no PII is needed.

OpenSearch host binding is `127.0.0.1:${OPENSEARCH_PORT}`. Deployed adapters use
`OPENSEARCH_URL`, `OPENSEARCH_USERNAME`, `OPENSEARCH_PASSWORD` and
`OPENSEARCH_VERIFY_CERTS` (on by default). Keep credentials in environment/secret
storage. The local unauthenticated configuration and residual risk are in ADR 018.
