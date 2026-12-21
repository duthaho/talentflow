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

`GET /v1/me` reports `features.search` as true only when the tenant's
`release.search.candidates` flag is enabled and the caller has `tenant:read`.
It is false for interviewers and falls back to false if flag evaluation fails.
The web uses this capability to show the search box; the search API enforces
the flag and permissions on every request.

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

## Candidate search API

`GET /v1/candidate-search` requires `tenant:read` and the tenant flag
`release.search.candidates` (off returns 404). Local flag definitions default on.
The interview picker continues to use `/v1/candidate-cases`.

`q` accepts 2–100 characters, at most ten name words, and no controls. Each word
must match a whole name token in Postgres or fuzzy requisition text in OpenSearch.
Name tokens retain the existing NFKC/casefold semantics; only requisition text is
accent-insensitive and fuzzy. Email queries require `candidate:pii:read` and send
only resolved IDs to OpenSearch. Per-word name lookups cap at 1,000 IDs; a response
with `name_match_truncated: true` asks the caller to narrow the search.

Repeat `stage`, `requisition_id`, `source`, `offer_status` or `recommendation`
parameters to select multiple values. Recommendation filtering and aggregation
require `interview:manage`. Facets apply every filter except their own; all inherit
the authenticated tenant and text query. `created_from`/`created_to` are inclusive
UTC dates. Results use `limit` (1–100) and an opaque `next_cursor`; resubmit the
current query and filters when paging. Cursors contain only sort values, so changing
filters while reusing a cursor cannot change tenant or permission scope.

All names, requisitions, offer statuses and masked/full emails are hydrated from
Postgres. Stale or foreign hits are omitted and increment
`talentflow_search_stale_hits_total`; `total` and facets describe the index snapshot.
Requests disable `_source` retrieval, suppress client HTTP/DB body instrumentation,
and redact `q` from access logs and API spans. Do not enable OpenSearch slowlogs or
client body logging. The actor's search bucket is separate from the list endpoint
and uses `RATE_LIMIT_REQUESTS_PER_MINUTE` with the existing Redis limiter. The
global IP bucket still applies before authentication and flag evaluation; the actor
bucket is an additional limit for permitted search requests. A failure of either
search rate-limit check returns the same fixed `search-unavailable` 503.

`search-unavailable` has a fixed 503 detail for an unreachable index, missing alias,
timeout or failed shard. Key-service failures retain `key-service-unavailable`.
Neither search failure changes API readiness. The generated OpenAPI contract in
`web/openapi.json` documents the request and response shapes.

Run `bash scripts/verify_search.sh` for disposable real-service acceptance, including
fixture T/N, scoped facets, a poisoned foreign hit, retention → outbox relay → broker
→ worker → API removal, and a stop/restart of the test-owned OpenSearch container.
The script records that container's handle as `DUTH66_TEST_OPENSEARCH_CONTAINER`
for the outage test and tears down only its own Compose project.
