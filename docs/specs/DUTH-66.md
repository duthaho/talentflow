# DUTH-66: Candidate search with an OpenSearch projection

## Context and problem

Checked against `main` at `701f5ea`:

- The only candidate search is `q` on `GET /v1/candidate-cases` (DUTH-122, narrowed by DUTH-68 D2). It matches an **exact email** or **whole name words** through HMAC blind indexes in Postgres (`app/modules/candidates/domain/pii_terms.py`). It has no ranking, no typo tolerance, no facets, and email queries require `candidate:pii:read`.
- ADR 001 plans CQRS-lite reads with "OpenSearch in stage 7"; ADR 003 picks OpenSearch (Apache-2.0); `docs/architecture.md` lists the Search context as "event-fed OpenSearch projection, alias swap rebuild". The AsyncAPI catalog already declares the `search.events` queue with binding keys `candidate_case.*.v1`, `interview.*.v1`, `offer.*.v1`.
- DUTH-68 (merged) forbids the index from holding candidate name, email or consent text, and requires it to stay rebuildable (`docs/specs/DUTH-68.md`, D2 and Constraints; ADR 015).
- The data model has **no `skills` and no `notes` fields**. The only free text about a candidate is interview feedback `comments`, which is not readable through the API and is excluded from events as role-restricted (`InterviewFeedbackSubmittedV1`).
- `candidate_case.erased.v1` is in the catalog as `reserved`, with `first_publisher: DUTH-66`. The retention purge (`SqlAlchemyRetentionRepository.purge_due`) crypto-shreds and anonymizes cases but publishes nothing, so no consumer learns about the erasure today.
- Requisition `title` and `department` are immutable after creation; only publication can change (`PATCH /v1/requisitions/{id}/publication`).

So the issue's "full-text over name, skills and notes" cannot be built as written. The requester settled the scope on 2026-12-18 (below).

## Decisions (requester, 2026-12-18, "OK all" on Q1–Q5)

- **D1 Indexed text.** OpenSearch full-text covers requisition title and department (accent-insensitive, typo-tolerant). The mapping reserves a `skills` field, left empty until DUTH-72 fills it. Feedback comments are not indexed. No new "notes" feature.
- **D2 Name search stays in Postgres.** One endpoint, `GET /v1/candidate-search`. Name and email terms resolve through the existing blind indexes; other terms and all facets go to OpenSearch; the server intersects them by candidate ID. Because `q` is one string, the intersection is applied per word: every word must match the candidate's name or the requisition text (see "How `q` is applied"). The index holds no PII and no blind-index material.
- **D3 Access.** The same roles that can list candidates (`tenant:read`). Email masked without `candidate:pii:read`. Interviewers get `403`. No new permission.
- **D4 Runtime.** OpenSearch runs in the default `docker compose up` with a capped heap (512 MB). If it is down, the search endpoint returns `503` problem+json; everything else keeps working.
- **D5 UI.** A new global search box in the app header with a results page and facet filters. The DUTH-122 interview-picker search is unchanged.

## Goals

- A recruiter finds candidates by requisition text (typo- and accent-tolerant), by exact email or whole name word, and narrows them with facets, in one search box.
- The search index is a disposable read model: it holds no candidate PII, can be rebuilt from Postgres at any time, and a rebuild causes no search downtime.
- Tenant isolation holds in the index, in the API and in the facet counts.
- Operators can see how far the projection is behind the write side.
- An ADR explains the projection pattern so the repo can teach it.

## Non-goals

- Indexing candidate name, email, consent text, blind indexes, ciphertext, feedback comments or scores, offer salary, or attachment contents/filenames.
- Substring, prefix, fuzzy or accent-insensitive **name** matching. Blind indexes support exact tokens only (DUTH-68 D2); `name_tokens` applies NFKC + casefold, nothing more.
- A notes feature, a skills editor, or resume parsing (DUTH-72).
- Semantic or vector search (DUTH-73).
- Changing `GET /v1/candidate-cases` or the interview picker.
- Searching entities other than candidate cases (offers, interviews, requisitions as results).
- OpenSearch security plugin, TLS, or multi-node cluster in the local stack (see Constraints).
- Publishing `candidate_case.erased.v1` with reason `data_subject_request` — that publisher is DUTH-69.

## Users and use cases

| Actor | Role | Use case |
|---|---|---|
| Recruiter | `recruiter` | Types "backend engneer" in the header box; sees candidates for "Backend Engineer" requisitions; narrows to stage `interviewing`; opens one. |
| Recruiter | `recruiter` | Types `ha.nguyen@example.com`; gets that exact candidate (email shown in full). |
| Tenant admin | `tenant_admin` | Same as recruiter; also filters by latest interview recommendation. |
| Hiring manager | `hiring_manager` | Types "Nguyen"; sees candidates whose name contains the word "Nguyen", with masked emails. No recommendation facet. |
| Auditor | `auditor` | Same visibility as hiring manager. |
| Interviewer | `interviewer` | No search box; the endpoint returns `403`. |
| Operator | — | Runs the rebuild command after a mapping change; watches the lag panel on the messaging dashboard. |

## Contract

### `GET /v1/candidate-search`

Auth: `tenant:read` (`require("tenant:read")`). Response `Cache-Control: private, no-store`.

| Parameter | Type | Rule |
|---|---|---|
| `q` | string, optional | Trimmed, 2–100 chars, no control characters (same validator as `GET /v1/candidate-cases`), at most 10 words; more → `422`. |
| `stage` | repeatable | Values of the candidate stage enum. |
| `requisition_id` | repeatable | IDs. |
| `source` | repeatable | `staff`, `careers`. |
| `offer_status` | repeatable | Offer status enum, plus `none`. |
| `recommendation` | repeatable | Feedback recommendation enum. **Requires `interview:manage`**; otherwise `403`. |
| `created_from`, `created_to` | date, optional | Inclusive range on `created_at`. |
| `cursor` | string, optional | Opaque; invalid → `422`. |
| `limit` | int | 1–100, default 25. |

How `q` is applied:

1. If `q` contains `@`, it is an email query. Without `candidate:pii:read` → `403` (same rule as today's `q`). With it, the blind index resolves the matching case ID (0 or 1).
2. Otherwise `q` is split into words with the same normalization as `name_tokens` (`parse_candidate_query`). For **each word**, the blind index resolves the set of cases whose name contains that word.
3. OpenSearch runs one query: a mandatory tenant filter, the facet filters, and one `must` clause **per word**. Each clause is satisfied when the word matches the candidate's name (an `ids` match on that word's set from step 2, boosted) **or** matches `requisition_title`, `requisition_department` or `skills` (full text, fuzzy, folded). For an email query the single clause is the `ids` match from step 1. Without `q`, it is a filtered browse sorted by `created_at desc`.

So every word has to match something, and words can match different fields:

| `q` | Result |
|---|---|
| `Nguyen` | Candidates with the name word "Nguyen", plus candidates on a requisition whose title or department contains "Nguyen" (none in practice). |
| `Nguyen backend` | Candidates named Nguyen **on** a "Backend …" requisition. Not every backend candidate, and not every Nguyen. |
| `backend engneer` | Candidates on "Backend Engineer" requisitions (typo tolerated). |
| `Nguyen Ha` | Candidates whose name contains both words: the same set `GET /v1/candidate-cases?q=Nguyen Ha` returns, plus any candidate where one word matches the name and the other matches requisition text. |
4. The page of IDs is hydrated from Postgres under the caller's tenant context (RLS) through the existing candidate presenter, which decrypts names and masks email per `candidate:pii:read`. IDs that are missing or anonymized in Postgres are dropped from the page (and counted in `talentflow_search_stale_hits_total`).

The blind-index step caps each word's ID set at 1,000. If any cap is hit, the response sets `name_match_truncated: true`.

Response `200`:

```json
{
  "items": [
    {
      "id": "…",
      "first_name": "…", "last_name": "…", "email": "h***@example.com",
      "stage": "interviewing", "source": "careers",
      "requisition": {"id": "…", "title": "Backend Engineer", "department": "Platform"},
      "offer_status": null,
      "created_at": "…",
      "matched_on": ["name", "requisition"]
    }
  ],
  "facets": {
    "stage": [{"value": "interviewing", "count": 12}],
    "requisition": [{"value": "…", "label": "Backend Engineer", "count": 9}],
    "source": [], "offer_status": [],
    "recommendation": []
  },
  "next_cursor": "…",
  "total": 42,
  "name_match_truncated": false
}
```

- Facet counts use multi-select semantics: each facet's counts apply every filter except its own.
- `facets.recommendation` is present only for callers with `interview:manage`.
- `total` counts index hits before hydration; a stale hit can make the page shorter than `limit` without changing `total`.
- Errors are RFC 9457 problem+json: `403` (permission), `422` (validation/cursor), `503` `…/search-unavailable` (OpenSearch unreachable or index alias missing), `503` `…/key-service-unavailable` (OpenBao down during hydration, DUTH-68 D5).
- The `q` value is redacted from the access log and spans exactly as for `GET /v1/candidate-cases` (DUTH-122 AC7/AC8).

### Indexed fields (index alias `candidates`)

One document per candidate case, `_id` = `candidate_case_id`.

| Field | Type | Source |
|---|---|---|
| `tenant_id` | keyword | case |
| `candidate_case_id` | keyword | case |
| `requisition_id` | keyword | case |
| `requisition_title` | text (folding analyzer) + `.raw` keyword | requisition |
| `requisition_department` | text (folding analyzer) + `.raw` keyword | requisition |
| `stage` | keyword | case |
| `source` | keyword | case |
| `offer_status` | keyword (`none` if no offer) | latest offer |
| `latest_recommendation` | keyword, nullable | latest submitted feedback |
| `skills` | text + keyword, empty | reserved for DUTH-72 |
| `created_at`, `terminal_at` | date | case |
| `projected_at` | date | projector clock |

**Never indexed:** first/last name, email, consent text, blind indexes, ciphertext, wrapped DEKs, feedback score and comments, interviewer IDs, offer salary/currency, attachment data. A schema test fails if the mapping or a produced document contains any field outside this table.

### Projection

- A new `search-worker` consumes `search.events` (bindings already in the catalog) with the shared transport, retries and DLQ of ADR 006.
- Events are **triggers, not data**: for each event the worker resolves the affected `candidate_case_id` (offer events via the offer row) and re-reads the case's current state from Postgres under that event's tenant context, then upserts the whole document. Duplicates and reordering are therefore harmless, and no inbox table is needed.
- `candidate_case.erased.v1` deletes the document.
- The retention purge publishes `candidate_case.erased.v1` (`reason: retention_expired`) in the purge transaction through `app/shared/events.py`. The catalog entry moves from `reserved` to `active`. Existing consumers already bind it (onboarding) or list it (webhooks).

### Rebuild

`docker compose run --rm search-worker rebuild` (module `app.workers.search_rebuild`):

1. Creates `candidates-v<UTC timestamp>` with the current mapping.
2. Loads every non-anonymized case from Postgres, tenant by tenant under each tenant's context, in bulk.
3. Ensures every change committed while it ran is in the new index.
4. Swaps the `candidates` alias to the new index in one `_aliases` call, then deletes older `candidates-v*` indices beyond the previous one (kept for rollback).

The live worker keeps running throughout; search keeps answering from the old index until the swap. How step 3 is guaranteed (for example the worker writing to every index behind a write alias, plus a document version that makes a stale bulk write lose) is a design decision for the `plan` step, but the outcome is fixed by AC4.

On first start, if the `candidates` alias does not exist, the worker runs the same rebuild before consuming.

### Lag metric

- `talentflow_search_projection_lag_seconds` (histogram): event `occurred_at` → document written, per applied event.
- `talentflow_broker_queue_depth{queue="search.events"}` and `talentflow_consumer_messages_total{consumer="search"}` reuse the existing metrics.
- `talentflow_search_stale_hits_total` (counter): hits dropped at hydration.
- The TalentFlow messaging dashboard gets a "Search projection" row: lag p50/p95, `search.events` depth (with DLQ), outcomes.

## Acceptance criteria

- AC1 (tenant isolation): Given tenants A and B each with candidates on a requisition titled "Backend Engineer" and a candidate named "Nguyen", when a tenant-A recruiter searches `q=backend` and `q=Nguyen` with no filters, then every item and every facet count comes from tenant A only, and a tenant-A ID filter for a tenant-B requisition returns zero hits. The test runs against a real OpenSearch. A unit test proves the query builder adds the tenant filter for every call, and the API accepts no tenant parameter.
- AC2 (PII boundary): Given seeded candidates with names, emails and consents, when the projection and a rebuild have run, then no document in any `candidates-v*` index contains a name token, email, consent text or blind index, and the mapping has no field outside the indexed-fields table.
- AC3 (search behaviour): Given seeded data, when a recruiter searches `q=backend engneer` (typo) or `q=platfórm` (accent), then candidates on "Backend Engineer" / "Platform" requisitions are returned. When they search an exact email they get that one candidate with the full email; a hiring manager doing the same gets `403`. A name-only query includes every candidate that `GET /v1/candidate-cases?q=` returns for the same term. Given a tenant with "Ha Nguyen" on a "Backend Engineer" requisition, "Lan Nguyen" on a "Designer" requisition and "Minh Tran" on a "Backend Engineer" requisition, when a recruiter searches `q=Nguyen backend`, then only Ha Nguyen is returned; `q=Nguyen` returns Ha and Lan; `q=backend` returns Ha and Minh. Facet counts follow multi-select semantics. An interviewer gets `403`; `recommendation` without `interview:manage` gets `403`.
- AC4 (zero-downtime rebuild): Given a populated index and a client searching continuously, when the rebuild command runs while new candidates are created and moved between stages, then no search request fails or returns an empty result set because of the rebuild, the alias points to the new index afterwards, and every change committed during the rebuild is visible in the new index.
- AC5 (projection freshness and erasure): Given the stack is running, when a candidate is created, changes stage, gets an interview, feedback or an offer decision, then the search result reflects it (p95 lag under 5 s on the seeded local stack). When the retention purge erases a case, then `candidate_case.erased.v1` is published, the document is deleted, and the case no longer appears in search.
- AC6 (fail closed and flag off): Given OpenSearch is stopped, when a client calls `/v1/candidate-search`, then it gets `503` problem+json `search-unavailable`, while `/v1/candidate-cases`, requisitions and reports still return `200` and API readiness is unchanged. Events queue up and are applied after OpenSearch returns. Given `release.search.candidates` is off for tenant A and on for tenant B, when a recruiter of each tenant calls `/v1/candidate-search`, then tenant A gets `404` problem+json and tenant B gets `200`, and tenant A's header shows no search box.
- AC7 (lag metric): The `talentflow_search_projection_lag_seconds` histogram, the `search.events` depth and the search consumer outcomes are on the messaging dashboard, scraped from the worker's `/metrics`.
- AC8 (web): Given a user with `tenant:read`, the app header shows a search box (hidden for interviewers and when the flag is off). Submitting it opens a results page with facet filters and cursor paging; each result links to the candidate detail. The search term is never written into the page URL or browser history (facet filters may be). Covered by component tests and a Playwright test.
- AC9 (docs and gates): ADR 018 (search read projection) and a runbook (rebuild, rollback to the previous index, OpenSearch down, DLQ replay) are merged; AsyncAPI marks `candidate_case.erased.v1` active and documents the search consumer; README's pattern table is updated. `ruff format --check`, `ruff check`, architecture tests, `pytest` with coverage ≥ 85%, the web build and Playwright E2E pass.

## Constraints

- Domain and application layers import no OpenSearch client (`tests/architecture`). The search port lives in a new `search` module; OpenSearch code stays in its infrastructure layer.
- One shared index for all tenants, isolated by a mandatory `tenant_id` filter added by the port, with tenant-based routing. Index-per-tenant is rejected in ADR 018 (cluster-state growth). Postgres RLS during hydration is the second gate: a leaked foreign ID cannot be hydrated.
- The worker reads Postgres under the event's tenant context; it never uses a role that bypasses RLS. The rebuild iterates tenants the same way.
- The index stays rebuildable from Postgres alone. No data lives only in OpenSearch.
- Configuration by name only: `OPENSEARCH_URL`, `SEARCH_INDEX_ALIAS` (default `candidates`), `OPENSEARCH_PORT` (host port, configurable like DUTH-113). Local compose runs a single node with the security plugin disabled and the port bound to `127.0.0.1`; this is a local-only setting, documented as such, like the other dev credentials in ADR 003.
- OpenSearch image tag pinned, healthcheck present, `OPENSEARCH_JAVA_OPTS=-Xms512m -Xmx512m`. This deviates from ADR 003's "heavy services behind a profile" by requester decision D4; ADR 018 records why.
- Feature flag `release.search.candidates` (flagd, per tenant, ADR 010) gates the header box and the endpoint (`404` when off). Default on in the local flag file.
- Catalog evolution stays additive (ADR 006): no event payload gains PII or new required fields.

## Risks

- **Stale overwrite during rebuild.** A bulk write that read Postgres before a change can land after the worker wrote the newer state. AC4 makes this a tested requirement; the plan must choose the mechanism.
- **Activating `candidate_case.erased.v1` reaches webhook subscribers.** The catalog already marks it `webhook: true`. Tenants subscribed to all events will start receiving it. Payload is IDs and reason only; called out in the PR and the webhook docs.
- **Laptop memory.** OpenSearch adds ~0.7–1 GB. Mitigated by the heap cap; the README lists the new total.
- **Name-match cap.** A very common name word in a large tenant can exceed 1,000 IDs; the response says so (`name_match_truncated`) instead of silently dropping matches.
- **Recommendation leakage.** `latest_recommendation` is in the index for all of a tenant's documents; only the API restricts it. Tests cover the `403` and the omitted facet.

## Open questions

None. Q1–Q5 were answered by the requester on 2026-12-18 ("OK all"); see Decisions.

## Rollout and rollback

1. Ship the OpenSearch service, the `search` module, the worker, the rebuild command and the erased-event publisher behind `release.search.candidates`. The first worker start builds the index.
2. Ship the web search box behind the same flag.
3. Turn the flag on for the seed tenants (local default).

Rollback: turn the flag off (box hidden, endpoint `404`); the projection can keep running or be stopped with no effect on writes. A bad rebuild is rolled back by pointing the alias at the previous index (runbook). The only non-search behaviour change is publishing `candidate_case.erased.v1`; reverting it means removing the publisher call, with no schema change to undo. No Alembic migration is expected.

## Plan

Inputs on DUTH-66, thread `01a28899-11ac`: Đông-SA (design), Diễm-QA (test plan), Hoàng-Security (threat model), all against spec head `20ff121`. This section summarizes them and fixes the decisions. The comments hold the full reasoning.

### Design summary (Đông-SA)

**Rebuild consistency (AC4): a sync alias, create-only bulk writes, then a reconcile pass.**
- Two aliases:
  - `candidates` is the read alias: one index, used by the API.
  - `candidates-sync` is the set of indices the projector writes to: live, previous, and the one being built.
- Rejected: an OpenSearch write alias can't fan out to several indices. An external document version would need a new column written by three contexts. A catch-up pass alone leaves a gap before the swap.
- **Worker, per event:** read state from Postgres, then resolve the `candidates-sync` members, then write the whole document to each member by concrete index name, routed by `tenant_id`. Resolving members after the read is the fence.
- **Rebuild steps:**
  1. Create `candidates-v<ts>` with refresh off and 0 replicas.
  2. Add it to `candidates-sync`.
  3. Bulk-load tenant by tenant with `op_type=create`. A `409` counts as success, because the worker already wrote fresher state.
  4. Reconcile: scan the index IDs first, then read Postgres IDs, then delete IDs the index has and Postgres lacks. This undoes "erased before a stale create".
  5. Restore settings and refresh.
  6. In one `_aliases` call, move `candidates` to the new index, keep the previous index in `candidates-sync` for rollback, and drop older ones.
- **Invariants:**
  - One projector, enforced by `pg_try_advisory_lock('search-projector')`. A `search-rebuild` lock blocks concurrent rebuilds.
  - The same routing on every write and delete.
  - Writes are filtered to each target index's mapped fields.
  - Mappings are never changed in place; a retyped field gets a new name.
  - At start, a rebuild removes orphan sync members left by a crashed run.

**Module boundary.**
- New `app/modules/search/`, added to `CLEAN_ARCHITECTURE_MODULES`. `opensearchpy` goes on the architecture test's forbidden list for domain and application.
- **Domain:** `CandidateSearchDocument` (exactly the indexed-fields table) and the query value objects. `SearchRequest` has no `tenant_id` field.
- **Application ports:** `CandidateSearchIndex`, `CandidateIndexWriter`, `CandidateIndexAdmin`, `CandidateStateReader`, `NameMatcher`, `CandidateHydrator`. The per-word semantics live in `application/search_candidates.py`, which reuses `parse_candidate_query`.
- **The query DSL is built in one place:** the pure function `infrastructure/opensearch_query.build_query(tenant_id, request)`.
- **Name lookup and hydration stay in `candidates`:**
  - New `candidates/infrastructure/name_lookup.py`, which does a per-word `name_tokens_bidx @> ARRAY[idx]` lookup with `LIMIT cap+1`.
  - A new `get_many` over the existing presenter.
  - The composition root (`app/api/search_router.py`) adapts them to the search ports. `search` never imports `candidates.infrastructure`.
- The state reader uses the `persistence.py` facades of candidates, organization, interviews and offers, as `reporting` does. That adds four read-only entries to `ALLOWED_CROSS_CONTEXT_PERSISTENCE_IMPORTS`.

**Worker.**
- First app-role worker: `DatabaseRole.APP`, NOBYPASSRLS, `install_tenant_context`. It has no `WORKER_DATABASE_URL` and no OpenBao credentials.
- Per event:
  - Bind the envelope `tenantid`.
  - Read one `REPEATABLE READ READ ONLY` snapshot.
  - Take the document `tenant_id` from the row, never from the event.
  - If the case is missing or anonymized, delete it, guarded by `ids` + `term tenant_id` + routing.
- **Resolving `offer.approval_recorded.v1`:** use `data.candidate_case_id` when present, otherwise `case_for_offer`. An unknown offer is acked as `skipped`.
- An unconsumed but bound event type is acked as `ignored`, not poison (ADR 006).
- The rebuild reads `tenant_ids()` from `tenants`, then binds each tenant in turn.

**Decisions taken at plan** (the spec contract is unchanged except where noted):
- `q` is capped at **10 words**; more gets `422` (Hoàng-Security T7, chosen over Đông-SA's 50). 10 × 1,000 IDs stays well under `index.max_terms_count`. This tightens the contract table.
- New dependency: `opensearch-py` (Apache-2.0, pinned). `pip-audit` and Trivy run on it and on the image in the stage-1 projection PR.
- No Alembic migration.

### Threat model (Hoàng-Security)

The **Must** controls below are security-review gates. A PR that misses one gets REQUEST CHANGES.

| Area | Must controls | Sub-issue |
|---|---|---|
| PII boundary | P1: `dynamic: strict` mapping plus an allowlist document builder. P2: canary-token AC2 test over every `candidates-v*` index (`_source`, `_mapping`, and a `multi_match` on `*` that expects 0 hits). P3: an email query sends only `ids` to OpenSearch. P4: no `q` or its words in OpenSearch-side logs or spans (client loggers at WARNING, `db.statement` stripped, slowlog off), with the DUTH-122 redaction tests extended. P5: `_source: false`, hydration only from Postgres. | Projection (P1, P2), API (P3–P5), infra part of projection (P4 slowlog) |
| Tenant isolation | T1: tenant `term` in `query.bool.filter`, never in `post_filter`; facets nested under it. T2: AC1 also checks `total` and every facet bucket. T3: worker reads under the APP role; tenant comes from the row; a missing row becomes a delete. T4: rebuild runs per tenant under the APP role. T5: the recommendation aggregation is not built without `interview:manage`. T6: the cursor carries only `search_after` values. T7: `match` only (no `query_string`), fuzzy limits, ≤ 10 words. | Projection (T3, T4), API (T1, T2, T5–T7) |
| Local OpenSearch | L1: bound to `127.0.0.1`; `DISABLE_SECURITY_PLUGIN=true`, `DISABLE_INSTALL_DEMO_CONFIG=true`; no Dashboards; CORS off. L2: the adapter supports `OPENSEARCH_USERNAME` / `OPENSEARCH_PASSWORD` and TLS verification, and refuses unauthenticated `http://` outside local. L3: ADR 018 records the exception and its residual risk. | Projection |
| Erased event | E1: published in the purge transaction; `tenantid` taken from the purged row; a two-tenant test checks webhook delivery. E2: payload stays `{candidate_case_id, reason}`, enforced by a schema test. E4: deletes reach the rollback index, which the sync alias provides; the runbook covers rollback. | Erased publisher (E1, E2), projection (E4) |

Should controls: P6 fixed `503` detail, P7 ADR note that DUTH-72 must re-run this threat model before filling `skills`, T8 own rate-limit bucket, E3 catalog/AsyncAPI/webhook contract flipped together with a subscriber changelog note.

Accepted residual risks: `total` as a name-word oracle (the same as today's `q`), and erased cases counted until their delete applies (bounded by AC5 lag, no PII).

### Test plan (Diễm-QA)

- **Fixtures.**
  - **T:** tenants A and B, each with Backend Engineer and Platform requisitions and Nguyen candidates. Stage, source, offer and recommendation counts differ between the tenants, so any leak shows up.
  - **N:** in tenant A, Ha Nguyen and Minh Tran are on Backend Engineer and Lan Nguyen is on Designer.
  - Synthetic PII canaries, every role, and tenant-scoped roles without RLS bypass.
- **Levels per AC.** Each sub-issue ships the tests for the ACs it owns (see the table below).
  - Unit tests cover query composition, the mapping allowlist and the histogram arithmetic.
  - Integration tests run against real OpenSearch, Postgres and RabbitMQ.
  - Playwright covers AC8 and the flag-off header.
- **Deterministic AC4.** Test-controlled barriers sit at bulk read, bulk write and before the swap.
  - Hold a stale bulk snapshot, commit a stage move plus a new candidate, let the live projection apply them, then release the stale write.
  - Assert that the new index and post-swap API hold every change, and that a concurrent query loop saw no failed or empty response.
  - Repeat with an erasure, and with a commit at the swap boundary.
  - No sleeps: explicit acknowledgements and deadlines only.
- **Deterministic AC5.**
  - Clock-controlled unit tests check the histogram math.
  - Separately, a warmed real stack runs a fixed 100-event workload and must show measured p95 lag < 5 s, with no forced refresh and no retry-until-green. Timeouts dump event IDs, queue/DLQ depth and worker logs.
- **CI.**
  - A new required `search-integration` job: a run-unique compose project; OpenSearch pinned to the compose tag, single node, 512 MB heap; migrated Postgres non-bypass roles, RabbitMQ and the existing OpenBao bootstrap; relay plus search worker. It uploads diagnostics on failure and always tears down.
  - `hiring-e2e` startup gains OpenSearch and the search worker.
  - Opt-in env vars: `DUTH66_TEST_OPENSEARCH_URL`, `DUTH66_TEST_POSTGRES_URL`, `DUTH66_TEST_RABBITMQ_URL`. Tests skip locally when these are unset. CI sets them all and fails on skipped acceptance cases.

### Sub-issues by stage

| Stage | Sub-issue | Handler | Goal and ACs | Depends on |
|---|---|---|---|---|
| 1 | **Publish `candidate_case.erased.v1` from the retention purge** | Quốc-BE | The purge records the event in its transaction. The catalog, AsyncAPI and webhook contract move to `active`. Subscriber changelog note. Covers AC5 (publishing part); E1, E2, E3, E5. | none |
| 1 | **Search projection: OpenSearch service, `search` module, search-worker, rebuild, lag metrics** | Quốc-BE | OpenSearch in default compose (L1, L2); `search` module with domain, ports and adapters; the APP-role worker; the sync-alias rebuild; erased → delete. Lag histogram, stale-hit counter and dashboard row. CI `search-integration` job; ADR 018 and runbook. Covers AC2, AC4, AC5 (freshness), AC7, AC9 (projection docs); P1, P2, P4 (slowlog), T3, T4, E4, L1–L3, P7. Tests erased handling with a synthetic envelope. | none |
| 2 | **`GET /v1/candidate-search` with per-word name matching** | Quốc-BE | `build_query`, `name_lookup`, `get_many` hydration, router; flag `release.search.candidates` (`404` when off); `503 search-unavailable`; `q` redaction; regenerated `web/openapi.json` and client types. Covers AC1, AC3, AC6, AC5 end to end (purge → gone); P3–P6, T1, T2, T5–T8. | both stage-1 issues |
| 3 | **Header search box and results page** | Hiếu-FE | Flag-gated header box hidden for interviewers; results page with multi-select facets and cursor paging; the term never in the URL or history; Playwright. README pattern table. Covers AC8 and the final AC9 gate. | stage 2 |

Every code sub-issue goes through `code_review → security_review → qa`. None gets a skip label.

The two stage-1 issues run in parallel. Each merges and verifies on its own: the publisher through its outbox and webhook tests, the projection through rebuild, lag and the PII boundary against real services. Đông-SA noted that the projection and API issues could merge into one without any contract change. I kept them separate so the AC4 mechanism and the tenant-isolation query each get a focused security review.
