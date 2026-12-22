# TalentFlow

TalentFlow is a **multi-tenant HR candidate workflow and case-management platform** (an applicant tracking system). It takes a candidate from application through interviews and a staged offer approval, with tenant isolation, role-based access, audit, optimistic concurrency and reliable asynchronous notifications.

It is a **learning showcase**: one complete, runnable application that shows how an enterprise system is designed, built, operated and evolved. Every pattern is backed by code, tests and a short doc or ADR you can read side by side. It is written for engineers who want to see enterprise patterns in a codebase small enough to read in an afternoon, not in slides.

> **Landing page:** [talentflow.duthaho.dev](https://talentflow.duthaho.dev) — try the candidate stage rules in your browser, no sign-up ([`apps/landing`](apps/landing/README.md), [ADR 012](docs/adr/012-static-marketing-site.md)).

> **Architecture:** modular monolith with Clean/Hexagonal boundaries per bounded context, CQRS-lite, transactional outbox, idempotent background delivery. Python 3.13, FastAPI, SQLAlchemy 2, PostgreSQL, Redis.

## Where it is going

The v2 plan (DUTH-43) makes TalentFlow fully runnable on a laptop: `docker compose up` brings up the API, workers, a Next.js web app and an all-open-source supporting stack — Keycloak, PostgreSQL + pgvector, Redis, RabbitMQ, OpenSearch, SeaweedFS (S3), ClamAV, Mailpit, OpenBao, flagd, OpenTelemetry + Grafana, GlitchTip and Ollama. There is no cloud deployment.

- [Roadmap](docs/roadmap.md) — nine stages, their issues and the patterns each one teaches
- [Architecture](docs/architecture.md) — current and target, with C4 diagrams
- [ADR 003: Local open-source runtime stack](docs/adr/003-local-open-source-runtime-stack.md) — why each service, its licence and the rejected alternative
- [ADR 004: Web BFF session and typed client](docs/adr/004-web-bff-session-and-typed-client.md) — where tokens live and how the client tracks the API contract
- [All docs](docs/README.md)

## Quick start

### Today

Requirements: Python 3.13 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync --all-groups
uv run python -m pytest                       # 63 tests, coverage gate 85%
uv run uvicorn app.main:app --reload          # SQLite, development header auth
curl http://127.0.0.1:8000/health/ready
```

The local Python server uses `X-Tenant-Id` and `X-Actor-Id` headers in development mode. With Docker, `docker compose up -d` starts the local OIDC stack, including the API on port 8000, RabbitMQ, the outbox relay and notification worker. `docker compose --profile workers up -d` additionally enables the scheduled retention worker.

Quality gates (same as CI):

```bash
uv run ruff format --check .
uv run ruff check .
uv run python -m pytest
```

Last local run, 2026-11-24: **63 passed, 87.94% coverage**.

### Target (stage 2, DUTH-50)

```bash
# Set POSTGRES_PASSWORD locally for the bootstrap administrator first.
docker compose up -d
make seed        # demo tenant + admin, recruiter, hiring manager, interviewer in Keycloak and the app
```

Open the web app at http://localhost:3000 and sign in with a seeded account (`admin@`, `recruiter@`, `manager@` or `interviewer@talentflow.local`, password `dev-demo-password`); the navigation follows the account's role. See [`web/README.md`](web/README.md). The seeded accounts also work with Keycloak's token endpoint for direct API calls.

All published Compose ports can be overridden without changing container-to-container
traffic. Copy `.env.example` to `.env`, then edit the port values in `.env` before
starting the stack, for example:

```bash
cp .env.example .env
# Edit .env: set POSTGRES_PASSWORD; KEYCLOAK_PORT=18081, WEB_PORT=13000, API_PORT=18000, ...
docker compose up -d --build
make seed
```

Then open `http://localhost:13000` and sign in normally. The Compose configuration
derives the browser redirect URLs, API issuer, calendar public URL and SeaweedFS
public URL from these values; the API JWKS URL remains the internal Keycloak address.
Keep the edited `.env` file in place for every later `docker compose` and `make seed`
call so they use the same ports. The imported Keycloak realm JSON starts with the
default web URL; `make seed` updates its redirect, web-origin, and logout URLs to
match `WEB_PORT`, so seeding is required after changing ports.

For browser QA on a runner with Snap Chromium, see the
[headless browser recovery runbook](docs/runbooks/agent-browser.md).

## Pattern catalog

Status reflects the code at commit `db1f7bc` (2026-11-24). A row moves to `implemented` in the PR that delivers it. Paths are relative to the repository root.

### Implemented

| Pattern | Why it matters | Where in code | Tests | ADR | Status |
| --- | --- | --- | --- | --- | --- |
| Modular monolith, inward dependency rule | Clear module seams without distributed-system cost; framework-free domain | [`app/modules/`](app/modules) | [`tests/architecture/test_dependency_rule.py`](tests/architecture/test_dependency_rule.py) | [001](docs/adr/001-modular-monolith-clean-architecture.md) | implemented |
| Explicit state machine | Illegal lifecycle moves are impossible, not just discouraged | [`app/modules/workflow/domain/candidate_state_machine.py`](app/modules/workflow/domain/candidate_state_machine.py) | [`tests/unit/modules/workflow/test_candidate_transitions.py`](tests/unit/modules/workflow/test_candidate_transitions.py) | [001](docs/adr/001-modular-monolith-clean-architecture.md) | implemented |
| Optimistic concurrency (`expected_version`) | Concurrent edits fail with 409 instead of silently overwriting | [`app/modules/candidates/infrastructure/sqlalchemy_repository.py`](app/modules/candidates/infrastructure/sqlalchemy_repository.py) | [`tests/integration/test_candidate_stage_transition.py`](tests/integration/test_candidate_stage_transition.py) | — | implemented |
| Policy object for staged approval | Approval order and roles drive both the write check and the inbox `can_decide` flag, testable without HTTP | [`app/modules/offers/domain/approval_policy.py`](app/modules/offers/domain/approval_policy.py) | [`tests/unit/modules/offers/test_approval_policy.py`](tests/unit/modules/offers/test_approval_policy.py), [`tests/integration/test_offer_approval.py`](tests/integration/test_offer_approval.py) | — | implemented |
| CQRS-lite query with cursor pagination | Reads skip aggregate loading; stable paging under inserts; sensitive read models keep ownership policy in the application layer and use opaque composite cursors | [`app/modules/candidates/application/list_candidates.py`](app/modules/candidates/application/list_candidates.py), [`app/modules/interviews/application/list_interviews.py`](app/modules/interviews/application/list_interviews.py) | [`tests/integration/test_candidate_list_query.py`](tests/integration/test_candidate_list_query.py), [`tests/integration/test_interview_list.py`](tests/integration/test_interview_list.py) | [001](docs/adr/001-modular-monolith-clean-architecture.md) | implemented |
| Transactional outbox | State changes and catalog events commit atomically; confirmed RabbitMQ relay | [`app/modules/notifications/application/outbox_publisher.py`](app/modules/notifications/application/outbox_publisher.py) | [`tests/integration/test_approval_outbox.py`](tests/integration/test_approval_outbox.py), [`tests/unit/modules/notifications/test_outbox_publisher.py`](tests/unit/modules/notifications/test_outbox_publisher.py) | [002](docs/adr/002-transactional-outbox.md) | implemented |
| Leased worker with retry and dead letter | Crashed workers' jobs are reclaimed; poison jobs stop retrying | [`app/modules/notifications/application/delivery_worker.py`](app/modules/notifications/application/delivery_worker.py) | [`tests/unit/modules/notifications/test_delivery_worker.py`](tests/unit/modules/notifications/test_delivery_worker.py) | [002](docs/adr/002-transactional-outbox.md) | implemented |
| Tenant-scoped RBAC | Every request is checked for tenant membership and role permission | [`app/modules/identity/security.py`](app/modules/identity/security.py) | [`tests/integration/test_tenant_rbac.py`](tests/integration/test_tenant_rbac.py) | — | implemented |
| PostgreSQL row-level tenant isolation (DUTH-67) | Missing predicates fail closed; cross-tenant writes are rejected | [`tenant_context.py`](app/shared/tenant_context.py), migration `d211a001` | [`test_tenant_rls.py`](tests/integration/test_tenant_rls.py) | [ADR 016: RLS](docs/adr/016-row-level-security.md), [performance evidence](docs/performance/DUTH-67-rls.md) | implemented |
| OIDC JWT validation with JWKS rotation | Standard tokens; signing-key rotation without restarts | [`app/modules/identity/infrastructure/jwt_validator.py`](app/modules/identity/infrastructure/jwt_validator.py) | [`tests/unit/modules/identity/test_jwt_validator.py`](tests/unit/modules/identity/test_jwt_validator.py), [`tests/integration/test_oidc_identity.py`](tests/integration/test_oidc_identity.py) | — | implemented |
| Audit trail with correlation IDs | Who did what, joinable across async work; written in the same transaction | [`app/modules/audit/`](app/modules/audit), [`app/api/audit_router.py`](app/api/audit_router.py) | [`tests/integration/test_tenant_rbac.py`](tests/integration/test_tenant_rbac.py), [`tests/integration/test_candidate_stage_transition.py`](tests/integration/test_candidate_stage_transition.py) | — | implemented |
| PII-safe audit timeline | Candidate audit metadata is exposed only through a default-deny, scalar-value allowlist | [`app/modules/audit/application/case_timeline.py`](app/modules/audit/application/case_timeline.py) | [`tests/integration/test_candidate_case_timeline.py`](tests/integration/test_candidate_case_timeline.py) | — | implemented |
| Fail-fast configuration, redacted secrets | Unsafe production config is rejected at startup; secrets never print | [`app/shared/settings.py`](app/shared/settings.py) | [`tests/unit/test_settings.py`](tests/unit/test_settings.py) | — | implemented |
| Distributed rate limiting | Limits hold across API replicas; trusted-proxy aware | [`app/shared/rate_limit.py`](app/shared/rate_limit.py) | [`tests/unit/test_rate_limit.py`](tests/unit/test_rate_limit.py) | — | implemented |
| Health probes, Prometheus metrics, JSON logs, trace propagation | Operable from day one: readiness, RED metrics, correlated logs | [`app/shared/observability.py`](app/shared/observability.py), [`app/api/health_router.py`](app/api/health_router.py) | [`tests/unit/test_health.py`](tests/unit/test_health.py) | — | implemented |
| Safe file upload (signature check, malware-scan port, private storage) | Uploaded CVs are untrusted input | [`app/modules/attachments/application/attachment_service.py`](app/modules/attachments/application/attachment_service.py), [`app/modules/attachments/infrastructure/filesystem_storage.py`](app/modules/attachments/infrastructure/filesystem_storage.py) | [`tests/integration/test_candidate_attachments.py`](tests/integration/test_candidate_attachments.py), [`tests/unit/modules/attachments/test_filesystem_storage.py`](tests/unit/modules/attachments/test_filesystem_storage.py) | — | implemented |
| Capability URL (revocable iCalendar feed, hashed token) | Calendar clients cannot send auth headers; the URL is the credential | [`app/modules/calendar/application/calendar_subscription.py`](app/modules/calendar/application/calendar_subscription.py) | [`tests/integration/test_calendar_subscriptions.py`](tests/integration/test_calendar_subscriptions.py) | — | implemented |
| Retention policy, legal hold, PII purge | Data minimization with a legal override, audited | [`app/modules/retention/application/retention.py`](app/modules/retention/application/retention.py) | [`tests/integration/test_candidate_retention.py`](tests/integration/test_candidate_retention.py) | — | implemented |
| PII-free reporting read model | Analytics without exposing candidate data | [`app/modules/reporting/application/pipeline_report.py`](app/modules/reporting/application/pipeline_report.py), [`web/src/components/reports/`](web/src/components/reports) (DUTH-56) | [`tests/integration/test_pipeline_report.py`](tests/integration/test_pipeline_report.py), [`web/src/components/reports/pipeline-report-view.test.tsx`](web/src/components/reports/pipeline-report-view.test.tsx) | — | implemented |
| Versioned schema migrations | Reviewable, repeatable schema changes; no `create_all` in production | [`migrations/versions/`](migrations/versions) | CI migration job in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | — | implemented |
| CI quality and security gates | Lint, tests, coverage, image smoke, CodeQL, Trivy on every PR | [`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`.github/workflows/security.yml`](.github/workflows/security.yml) | the workflows themselves | — | implemented |
| Hiring browser E2E | Verify the multi-role hiring flow, SMTP delivery and stale-version recovery against Compose | [`web/playwright.config.ts`](web/playwright.config.ts), [run guide](docs/testing-e2e.md) | [`web/e2e/hiring.spec.ts`](web/e2e/hiring.spec.ts) | ADR-003, ADR-004 | implemented |

### Planned

| Pattern | Why it matters | Where in code | Tests | ADR | Status |
| --- | --- | --- | --- | --- | --- |
| Module-owned routers and persistence | Boundaries enforced, not just foldered (DUTH-45) | — | — | [001](docs/adr/001-modular-monolith-clean-architecture.md) | planned — stage 2 |
| RFC 9457 Problem Details | One machine-readable error contract (DUTH-46) | — | — | — | planned — stage 2 |
| Long-running workers, graceful shutdown, advisory-lock scheduling (DUTH-47) | No lost leases on deploy; one retention run at a time | [`app/shared/worker_runtime.py`](app/shared/worker_runtime.py), [`app/workers/retention.py`](app/workers/retention.py) | [`tests/unit/test_worker_runtime.py`](tests/unit/test_worker_runtime.py), [`tests/unit/modules/notifications/test_delivery_worker.py`](tests/unit/modules/notifications/test_delivery_worker.py) | — | implemented |
| SMTP adapter to Mailpit (DUTH-48) | Email visible locally without a provider account | [`app/modules/notifications/infrastructure/smtp_email.py`](app/modules/notifications/infrastructure/smtp_email.py) | [`tests/integration/test_smtp_email.py`](tests/integration/test_smtp_email.py) | [003](docs/adr/003-local-open-source-runtime-stack.md) | implemented |
| S3 storage with presigned downloads (DUTH-49) | Bytes never stream through the API; short-lived links after authz | [`app/modules/attachments/infrastructure/s3_storage.py`](app/modules/attachments/infrastructure/s3_storage.py) | [`tests/integration/test_seaweedfs_s3.py`](tests/integration/test_seaweedfs_s3.py), [`tests/integration/test_candidate_retention.py`](tests/integration/test_candidate_retention.py) | [003](docs/adr/003-local-open-source-runtime-stack.md) | implemented |
| One-command stack and Keycloak (DUTH-50) | Runnable by anyone with real OIDC tokens and seeded roles | — | — | [003](docs/adr/003-local-open-source-runtime-stack.md) | planned — stage 2 |
| Browser OIDC (code + PKCE) through a BFF session, generated typed API client (DUTH-51) | No tokens in the browser; client and API cannot drift | [`web/src/lib/auth/`](web/src/lib/auth), [`web/src/lib/api/`](web/src/lib/api) | [`web/src/lib/auth/auth-service.test.ts`](web/src/lib/auth/auth-service.test.ts), [`web/src/lib/api/bff-proxy.test.ts`](web/src/lib/api/bff-proxy.test.ts) | [004](docs/adr/004-web-bff-session-and-typed-client.md) | implemented |
| Conflict-aware UI for optimistic locking (DUTH-52) | Users see "changed by someone else" instead of losing work; illegal moves are not droppable | [`web/src/components/pipeline/`](web/src/components/pipeline), [`web/src/lib/pipeline/`](web/src/lib/pipeline) | [`web/src/components/pipeline/pipeline-board.test.tsx`](web/src/components/pipeline/pipeline-board.test.tsx), [`web/src/lib/pipeline/stages.test.ts`](web/src/lib/pipeline/stages.test.ts) | — | implemented |
| Permission-aware detail panels with server-driven upload rules (DUTH-53) | Each role sees only what it may read; client checks can't drift from the API's limits | [`web/src/components/candidate-detail/`](web/src/components/candidate-detail), [`web/src/lib/candidates/`](web/src/lib/candidates) | [`web/src/components/candidate-detail/candidate-detail.test.tsx`](web/src/components/candidate-detail/candidate-detail.test.tsx), [`web/src/lib/candidates/detail.test.ts`](web/src/lib/candidates/detail.test.ts) | — | implemented |
| End-to-end tests against the real stack (DUTH-57) | The hiring flow is proven in a browser on every PR | — | — | — | planned — stage 4 |
| Versioned event envelope and AsyncAPI catalog (DUTH-58) | Explicit integration contracts and evolution rules; payloads carry ids only | [`docs/events/asyncapi.yaml`](docs/events/asyncapi.yaml) | [`tests/unit/test_event_catalog.py`](tests/unit/test_event_catalog.py), `asyncapi validate` in [`.github/workflows/ci.yml`](.github/workflows/ci.yml) | [006](docs/adr/006-integration-event-contract.md) | implemented |
| Outbox relay to RabbitMQ, inbox dedup, DLQ (DUTH-59) | At-least-once delivery, exactly-once database effect | [`app/shared/rabbitmq.py`](app/shared/rabbitmq.py), [`event_consumer.py`](app/modules/notifications/application/event_consumer.py) | [`test_rabbitmq_outbox.py`](tests/integration/test_rabbitmq_outbox.py), [`test_event_producers.py`](tests/integration/test_event_producers.py) | [003](docs/adr/003-local-open-source-runtime-stack.md), [006](docs/adr/006-integration-event-contract.md) | implemented |
| Idempotency keys (DUTH-60) | Safe client retries for POST commands | `app/api/idempotency.py`, `app/shared/idempotency.py` | `tests/integration/test_idempotency.py`, `tests/integration/test_idempotency_postgres.py` | [005](docs/adr/005-idempotency-keys.md) | implemented |
| ETag / If-Match conditional requests (DUTH-61) | HTTP-native optimistic concurrency | `app/api/conditional_requests.py`, `app/shared/concurrency.py`, `web/src/lib/api/precondition.ts` | `tests/integration/test_conditional_requests.py`, `web/src/lib/api/precondition.test.ts` | [007](docs/adr/007-conditional-requests.md) | implemented |
| Signed outbound webhooks with SSRF guard (DUTH-62) | Verifiable integrations that cannot reach internal hosts | — | — | [008](docs/adr/008-outbound-webhooks.md) | planned — stage 5 |
| Public self-apply with abuse controls (DUTH-63) | Handling anonymous, untrusted input and consent | — | — | — | planned — stage 5 |
| Saga / process manager with compensation (DUTH-64) | Durable onboarding with reverse compensation | [API and worker](app/modules/onboarding), [`app/api/onboarding_router.py`](app/api/onboarding_router.py), [web panel](web/src/components/candidate-detail/onboarding-panel.tsx), [hire dialog](web/src/components/pipeline/hire-dialog.tsx) (DUTH-153) | [Acceptance tests](tests/integration/test_onboarding_services.py), [`onboarding-panel.test.tsx`](web/src/components/candidate-detail/onboarding-panel.test.tsx), [`pipeline-board.test.tsx`](web/src/components/pipeline/pipeline-board.test.tsx), [`web/e2e/onboarding.spec.ts`](web/e2e/onboarding.spec.ts) | [ADR 011](docs/adr/011-onboarding-process-manager.md), [runbook](docs/onboarding.md) | implemented |
| Feature flags via OpenFeature + flagd (DUTH-65) | Per-tenant rollout and kill switches without redeploy | [`flags/talentflow.flagd.json`](flags/talentflow.flagd.json), [`app/modules/feature_flags/`](app/modules/feature_flags), [`web/src/lib/nav.ts`](web/src/lib/nav.ts), [`web/src/components/webhooks/`](web/src/components/webhooks) | [`tests/integration/test_feature_flags_api.py`](tests/integration/test_feature_flags_api.py), [`tests/unit/test_feature_flags_file.py`](tests/unit/test_feature_flags_file.py), [`web/src/components/webhooks/webhooks-workspace.test.tsx`](web/src/components/webhooks/webhooks-workspace.test.tsx), [`web/e2e/feature-flags.spec.ts`](web/e2e/feature-flags.spec.ts) | [003](docs/adr/003-local-open-source-runtime-stack.md), [010](docs/adr/010-feature-flags.md) | implemented |
| Search read projection in OpenSearch (DUTH-66) | Full-text search, rebuildable with zero downtime | [`app/modules/search/`](app/modules/search), [`app/api/search_router.py`](app/api/search_router.py), [web search](web/src/components/search) | [`test_search_projection.py`](tests/integration/test_search_projection.py), [`test_search_api_real.py`](tests/integration/test_search_api_real.py), [`search-results.test.tsx`](web/src/components/search/search-results.test.tsx), [`web/e2e/search.spec.ts`](web/e2e/search.spec.ts) | [003](docs/adr/003-local-open-source-runtime-stack.md), [018](docs/adr/018-candidate-search-projection.md) | implemented |
| Envelope encryption and crypto-shredding with OpenBao (DUTH-68) | PII unreadable at rest; deletion by destroying keys | — | — | [003](docs/adr/003-local-open-source-runtime-stack.md) | planned — stage 7 |
| Data subject access export (DUTH-69) | Privacy rights as a product feature | — | — | — | planned — stage 7 |
| Hash-chained, tamper-evident audit (DUTH-70) | Per-tenant serialized appends; detect edits, gaps and truncation | [`chain.py`](app/modules/audit/infrastructure/chain.py), [`audit_verify.py`](app/workers/audit_verify.py) | [`test_audit_chain.py`](tests/integration/test_audit_chain.py) | [013](docs/adr/013-tamper-evident-audit-chain.md) | implemented |
| LLM gateway with guardrails and offline evals (DUTH-71) | AI behind one port: redaction, budgets, audit, testable | — | — | planned with DUTH-71 | planned — stage 8 |
| AI resume parsing with human confirmation (DUTH-72) | Assistive AI, a human decides | — | — | — | planned — stage 8 |
| Semantic matching with pgvector (DUTH-73) | Embeddings in the system of record; advisory scores only | — | — | [003](docs/adr/003-local-open-source-runtime-stack.md) | planned — stage 8 |
| Cited feedback summaries (DUTH-74) | Summaries traceable to their sources | — | — | — | planned — stage 8 |
| Error tracking with PII scrubbing (DUTH-75) | Crashes reported without leaking candidate data | — | — | [003](docs/adr/003-local-open-source-runtime-stack.md) | planned — stage 9 |
| SLO-based load tests (DUTH-76) | Performance claims backed by a baseline | — | — | — | planned — stage 9 |
| SBOM, image signing, licence policy (DUTH-77) | Verifiable supply chain | — | — | — | planned — stage 9 |
| STRIDE threat model and audit (DUTH-78) | Security reasoning written down and checked | — | — | — | planned — stage 9 |

## Domain at a glance

| Context | Responsibility |
| --- | --- |
| Organization | tenants, memberships, requisitions |
| Candidates | case creation, list and filter, lifecycle transitions |
| Interviews | scheduling, one structured feedback per interview |
| Offers | hiring manager → tenant admin approval, immutable decisions |
| Notifications | RabbitMQ inbox consumer, email delivery with retry |
| Audit, Attachments, Calendar, Reporting, Retention | evidence, secure documents, iCalendar feeds, PII-free reports, data retention |

Candidate lifecycle: `applied → screening → interviewing → offer_pending_approval → offer_approved → hired`, with `offer_rejected`, `rejected` and `withdrawn` exits. See [architecture](docs/architecture.md#5-candidate-workflow-and-concurrency).

Staff can publish jobs from Settings → Requisitions or through the
[requisition publication API](docs/requisition-publication.md). The public careers
page follows in DUTH-127.

## Configuration notes

- Settings are validated at startup (`app/shared/settings.py`). With `APP_ENV=production` the app requires `AUTH_MODE=oidc_jwt`, PostgreSQL, Redis, explicit HTTPS CORS origins, HTTPS OIDC and calendar URLs, an absolute attachment root and ClamAV scanning. Production also requires `WEBHOOK_SECRET_KEYS` (a keyring of `kid:base64-of-32-random-bytes`) and `WEBHOOK_SECRET_ACTIVE_KEY_ID` (an id in that ring); the public development key is rejected. Supply both to the API, migration and worker containers through the environment/secret manager. See [webhook key operations](docs/webhooks/operations.md#keys-and-rotation).
- Calendar links are capped by `CALENDAR_MAX_ACTIVE_LINKS_PER_INTERVIEWER` (default 10; creation at the cap returns 409). The retention worker purges links inactive for more than `CALENDAR_SUBSCRIPTION_RETENTION_DAYS` (default 30), with audit evidence. Feeds require current interviewer membership. See [calendar lifecycle and API contract](docs/calendar-subscriptions.md).
- Variable names are listed in [`.env.example`](.env.example). Values there are local development defaults only. Never commit real credentials.
- `NOTIFICATION_EMAIL_ADAPTER=smtp` is the local default and sends to Mailpit at `mailpit:1025`; set `NOTIFICATION_EMAIL_ADAPTER=sendgrid` with `SENDGRID_API_KEY` to use SendGrid instead. `NOTIFICATION_FROM_EMAIL` is always required.

## Repository layout

```text
app/            FastAPI app, modules (domain / application / infrastructure), shared kernel
migrations/     Alembic revisions
tests/          unit, integration and architecture tests
web/            Next.js web app (BFF session, generated API client)
apps/landing/   public landing page: static Next.js export on Cloudflare Workers
docs/           architecture, roadmap, ADRs, runbooks
scripts/        PostgreSQL backup/restore, demo seed, OpenAPI export, landing demo rules
infra/opentofu/ legacy AWS foundation — out of scope, not maintained
```

RabbitMQ relay, retry/DLQ inspection and replay: [event operations](docs/events/operations.md).

### Public careers

Publish a requisition, then visit `/careers/<tenant-slug>` without signing in.
Applicants consent to the displayed wording and submit a clean PDF or DOCX. Staff
see the source and immutable consent record on candidate detail. No applicant
confirmation email is sent. See [ADR-009](docs/adr/009-public-careers-intake.md).

- `CAREERS_APPLY_LIMIT_PER_HOUR`: per visitor IP, default 5.
- `CAREERS_APPLY_LIMIT_PER_EMAIL_PER_DAY`: per tenant and normalized email, default 3.
- `CAREERS_TRUSTED_PROXY_HOPS`: web ingress trusted proxy count, default 0 (socket peer).
- `RATE_LIMIT_TRUSTED_PROXY_CIDRS`: compose trusts only the fixed web `/32`.
- `ATTACHMENT_MAX_BYTES`: keep the same value in web and API, default 5242880.

Start web through `npm run dev`, `npm start`, or the Docker image command so its
socket ingress hook is loaded. The deployed API must be reachable only through
web. The development loopback API port does not trust forwarded addresses. Public
listing and consent cache for approximately 60 seconds. Changes in publication
are enforced immediately on applications.

Opt-in tests use disposable local services only: `CAREERS_CLAMD_PORT`,
`CAREERS_TEST_DATABASE_URL`, `CAREERS_TEST_REDIS_URL`. Run
`uv run python -m pytest tests/integration/test_careers_live.py` with those set
for real scanner, PostgreSQL race, and Redis evidence.

For the careers migration PostgreSQL round trip, set
`CAREERS_MIGRATION_DATABASE_URL` and `MIGRATION_DATABASE_URL` to the migrator
connection of a disposable database and run
`uv run python -m pytest tests/integration/test_careers_migration.py`. It verifies
upgrade/downgrade/upgrade while preserving the webhook schema and existing endpoint.

## Audit integrity

Verify audit integrity with `make audit-verify` or `uv run python -m app.workers.audit_verify --tenant TENANT_ID` (`WORKER_DATABASE_URL` selects the database). See [ADR 013](docs/adr/013-tamper-evident-audit-chain.md) for the hash format, threat model and coordinated migration rollout.

## PostgreSQL roles (DUTH-210)

Set `POSTGRES_PASSWORD` locally before starting Compose. The bootstrap administrator
is `postgres`; its credential is passed only to PostgreSQL and `db-bootstrap`.
Configure `POSTGRES_APP_PASSWORD`, `POSTGRES_WORKER_PASSWORD`, and
`POSTGRES_MIGRATOR_PASSWORD` locally; Compose supplies development placeholders
when those three are unset. Production rejects placeholders.

| Process | URL variable | Database identity | Rights |
| --- | --- | --- | --- |
| API | `DATABASE_URL` | `talentflow_app` | DML, no RLS bypass |
| Registered workers | `WORKER_DATABASE_URL` | `talentflow_worker` | DML with explicit RLS bypass |
| Alembic / demo seed | `MIGRATION_DATABASE_URL` | `talentflow_migrator` | Object owner with RLS bypass |

All three roles are non-superusers without memberships. Runtime roles cannot
create objects, truncate tables, assume the migrator role, or read `alembic_version`.
`db-bootstrap` runs before migrate/seed and corrects role attribute drift; it never
reassigns legacy objects. On an old local volume it exits 1 with reset instructions.
After backing up anything you need, run `docker compose down -v`,
`docker compose up -d --build`, then `make seed`. This reset deletes local volumes.
See the [backup/restore runbook](docs/runbooks/backup-restore.md).

`DatabaseRole` and `DatabaseWorker` in `app/shared/database.py` register the allowed
engine purposes and worker entry points: outbox relay, notification, webhook,
onboarding, retention, audit verification, and webhook secret rewrap. Each worker
engine emits one `db.bypass_engine_opened` event with role, worker and
`application_name`, without a URL. PostgreSQL connection logging records the role;
`application_name` is an operator label, not an authenticated identity. Workers
retain application tenant predicates because their bypass remains broad.
The API refuses a superuser connection and warns on a bypass role (rollback signal),
exporting `talentflow_db_app_role_bypasses_rls` as 0 or 1.
PostgreSQL startup relies on Alembic; only SQLite uses `create_all`.

For disposable PostgreSQL tests, bootstrap roles, migrate with
`MIGRATION_DATABASE_URL`, and run `uv run python -m pytest` with `DATABASE_URL`
set to app and `WORKER_DATABASE_URL` set to worker. Onboarding, outbox and audit
runtime test URLs use worker; careers, webhook and publication test URLs use app.
Schema creation and migration fixtures use the migrator URL. CI runs bootstrap
twice and tests the old-volume guard. DUTH-210 does not enable RLS policies;
DUTH-211 adds those and the tenant context.

## License

TalentFlow is licensed under [Apache-2.0](LICENSE).
Fonts in `docs/design/DUTH-164/prototypes` remain licensed under OFL-1.1.

### PII key-service foundation (DUTH-212)

Compose includes persistent OpenBao, service-specific AppRoles and a file audit
device. This release provisions tenant keys; candidate storage changes follow in
DUTH-213. See [ADR 015](docs/adr/015-pii-envelope-encryption.md) for configuration,
unseal/restart, existing-tenant provisioning and backup boundaries. Reproduce the
mandatory `pii-openbao` CI suite with `bash scripts/verify_pii_openbao.sh`.

Candidate PII expand/dual-write rollout and resumable verification: [PII backfill runbook](docs/runbooks/pii-backfill.md).

PII KEK rotation, candidate/tenant crypto-shredding and backup limits: [key operations runbook](docs/runbooks/pii-key-operations.md).

Plaintext column removal, live-row guard, physical cleanup and restore-only rollback:
[PII contract runbook](docs/runbooks/pii-contract.md).

### Candidate ciphertext reads (DUTH-214)

Candidate APIs and interview/onboarding/notification readers now use envelope
ciphertext. Email is masked without `candidate:pii:read`. Candidate search matches
**exact email, or whole name words**; email queries require that permission.
Crypto-shred purge deletes the live DEK and tombstones command replays without an
OpenBao call. See the [cutover and rollback runbook](docs/runbooks/pii-read-cutover.md).
Plaintext dual writes remain until DUTH-216, and column removal is DUTH-217.
