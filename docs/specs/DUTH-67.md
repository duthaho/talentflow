# DUTH-67: Postgres Row-Level Security for tenant isolation

## Context and problem

TalentFlow is multi-tenant. Today every tenant boundary is an application predicate: repositories add `WHERE tenant_id = :actor_tenant`, and the tenant comes from `resolve_actor` (`app/modules/identity/security.py`), which reads it from the JWT `tenant_id` claim or, in header mode, from `X-Tenant-Id`, then checks the membership. One missing predicate in any of the ~90 files that touch `tenant_id` would leak another tenant's candidates, offers or audit trail. Nothing in the database stops it.

Stage 7 of DUTH-43 adds Row-Level Security (RLS) as defense in depth: the database itself refuses cross-tenant rows even when the application forgets the predicate. DUTH-68 (PII encryption) builds on the session and tenant context introduced here, so this contract has to be settled first.

State of `main` at `ba71c5d`:

- One Postgres role, `talentflow`, owns every table and is used by the API, by all workers, by `alembic upgrade head` (the `migrate` service) and by `scripts/seed_demo.py`. It is the `POSTGRES_USER` of the container, so it is a superuser. Superusers always bypass RLS.
- `DATABASE_URL` is the only database setting (`app/shared/settings.py`). The API builds one engine in `create_app` (`app/main.py`). Each worker builds its own through `build_session_factory(settings.database_url)` (`app/workers/*.py`, `app/modules/notifications/application/run_*.py`).
- The request session (`get_session`, `app/shared/database.py`) and the actor are separate dependencies. `resolve_actor` opens its own short session to check the membership.
- 30 mapped tables. 28 have a non-null `tenant_id`. `tenants` and `users` are global.
- API paths that run before a tenant is known: the public careers routes resolve `tenants.slug` (`app/api/public_careers_router.py`), and the iCal feed `GET /v1/calendar-feeds/{token}.ics` finds the subscription by its token alone (`app/api/calendar_router.py`).
- Unit and API tests run on SQLite. Postgres-backed integration tests are env-gated (`ONBOARDING_TEST_DATABASE_URL`, `DUTH59_TEST_POSTGRES_URL`), and CI runs them against a `postgres:17` service after `alembic upgrade head`.
- In non-production, `create_app` runs `Base.metadata.create_all` at startup.

## Proposed decisions (pending the requester)

These defaults are proposed by Phương-CTO and asked on the issue. The spec is written against them. Each one is marked **(proposed)** until duthaho confirms or changes it.

1. **(proposed) Three login roles, least privilege.**
   - `talentflow_migrator` owns the schema and runs Alembic and the seed. `NOSUPERUSER`, `BYPASSRLS`. It is never used by a long-running process.
   - `talentflow_app` is used by the API only. `NOSUPERUSER`, `NOBYPASSRLS`, not a table owner. It has DML on application tables and no DDL.
   - `talentflow_worker` is used by the background workers. `NOSUPERUSER`, `BYPASSRLS`, not a table owner, DML only. This is the "explicit bypass role" of AC2.
   - Every tenant-owned table has `ENABLE` **and** `FORCE ROW LEVEL SECURITY`, so even the owner is filtered unless it has `BYPASSRLS`.
   - The `postgres` superuser is only used by the container init script that creates the roles.
2. **(proposed) Per-worker bypass, not per-message tenant context.** Workers keep reading across tenants (the outbox relay, webhook dispatcher and retention sweep are cross-tenant by nature). Running every worker per tenant is a larger redesign, so it is left as a follow-up.
3. **(proposed) "Audited bypass" means four checkable things,** not a row in `audit_events` per query:
   - a single registry, `DatabaseRole` in `app/shared/database.py`, names which entry points may open a bypass engine;
   - an architecture test fails if anything under `app/api/` or the request path builds an engine from the worker or migrator URL;
   - every bypass engine sets `application_name=talentflow-<worker>` and logs one structured `db.bypass_engine_opened` event at startup;
   - Postgres in Compose runs with `log_connections=on`, so every bypass connection is in the database log with its role and application name.
4. **(proposed) `tenants` and `users` stay without RLS in this issue.** They have no `tenant_id`. `users` is the identity directory shared across tenants. A membership-based policy on `users` is a follow-up and is listed as a residual risk.
5. **(proposed) Performance budget.** The k6 harness only arrives in stage 9 (DUTH-76). This issue adds a repeatable benchmark script instead, with a **p95 regression budget of 10%** on the measured queries.

## Goals

- A query run by the API role that has no tenant predicate returns only rows of the request's tenant, and a write with another tenant's `tenant_id` is rejected.
- The tenant context is set per transaction, in exactly one place, and is fail-closed: with no tenant set, tenant-owned tables return no rows.
- Every process that can see across tenants does so through a named, registered, logged role.
- The performance cost is measured, written down and inside the budget.
- ADR 013 explains the role model, the session context, the bypass rules and the trade-offs, so the pattern can be taught.

## Non-goals

- Replacing the application predicates. They stay. RLS is the second layer, not the only one.
- Running workers per tenant without bypass (follow-up, see decision 2).
- RLS on `tenants` and `users` (follow-up, see decision 4).
- Column-level encryption of PII (DUTH-68).
- Database-per-tenant or schema-per-tenant.
- SQLite parity. RLS exists only on Postgres; SQLite tests keep relying on the application predicates.

## Users and use cases

- **Tenant users (recruiter, interviewer, hiring manager, admin, auditor):** nothing changes in behaviour. The only effect they could see is a missing row if a predicate were broken, instead of another tenant's row.
- **Security reviewer (Hoàng-Security), learners reading the repo:** can point to the policy, the session hook, the bypass registry and a test that proves isolation without the application predicate.
- **Operator:** can see in the Postgres log which process connected with a bypass role, and can roll back by switching the API to the previous role.

## Acceptance criteria

- **AC1 (isolation without the repository).** Given two tenants A and B with rows in every tenant-owned table, when a test opens a `talentflow_app` session with tenant context A and runs a raw `SELECT * FROM <table>` without a tenant predicate, then it gets only A's rows, for every one of the 28 tables. The test enumerates tables from the metadata, so a new tenant-owned table without a policy fails it.
- **AC2 (writes).** Given tenant context A, when the app role inserts or updates a row to `tenant_id = B`, then Postgres rejects it (`WITH CHECK` violation) and the API turns it into a 500 problem+json without leaking B's id.
- **AC3 (fail-closed).** Given an app-role session with no tenant context, when it selects from any tenant-owned table, then it gets zero rows. Given a tenant context set in one transaction, when the next transaction on the same pooled connection runs, then the context is gone (`set_config(..., is_local => true)`).
- **AC4 (request path).** Given an authenticated request, the request session and the session `resolve_actor` uses both carry the actor's tenant before their first tenant-owned query. A test proves it by calling an existing endpoint through the app role on Postgres and asserting `current_setting('app.tenant_id')` inside the transaction.
- **AC5 (pre-tenant paths).** The public careers routes still list requisitions and accept applications for a slug. The iCal feed still serves a valid token. The feed resolves the token to its tenant through a narrow `SECURITY DEFINER` function that returns only the tenant id for a token hash, then sets the context. A wrong token still returns 404.
- **AC6 (explicit, audited bypass).** Given the role registry, the API engine connects as `talentflow_app` and each worker as `talentflow_worker`. The architecture test fails if `app/api/**` or `app/modules/*/api` imports the worker or migrator URL. Each worker logs `db.bypass_engine_opened` with its name once at startup. `log_connections=on` in Compose shows the role and `application_name` per connection. The roles' attributes (`BYPASSRLS`, `NOSUPERUSER`, ownership) are asserted by an integration test against `pg_roles`.
- **AC7 (migrations).** Given an empty database, when `alembic upgrade head` runs as `talentflow_migrator`, then all policies exist and `alembic downgrade -1` removes them cleanly. The migration is expand-only: it adds policies and grants, and drops no column.
- **AC8 (performance).** A benchmark script (`scripts/bench_rls.py`) seeds 10 tenants × 2,000 candidate cases with interviews, offers and audit events, then measures p50/p95 over 200 runs of five representative reads: pipeline board list, candidate detail with timeline, interview list, offer approval inbox, and reporting funnel. It runs once as the owner without RLS and once as the app role with RLS. The p95 regression is ≤ 10% for each query. Results and `EXPLAIN` excerpts showing the `tenant_id` index is still used are committed to `docs/performance/DUTH-67-rls.md`.
- **AC9 (stack still works).** `docker compose up` plus the seed step gives the same working login and hiring flow, and the existing Playwright E2E passes against it.
- **AC10 (docs).** ADR 013 "Row-Level Security for tenant isolation" is added. The README pattern catalog gets a row. `docs/architecture.md` and the backup/restore runbook name the three roles. New env names are listed by name only.

## Constraints

- PostgreSQL 17 (Compose and CI). Policies use `current_setting('app.tenant_id', true)`. A missing or empty setting must compare as no match, never as "all tenants".
- The domain and application layers stay framework-free (`tests/architecture`). The tenant context is set in infrastructure (session factory / dependency), not in handlers.
- Schema changes go through Alembic, expand/contract compatible. `create_all` at startup cannot run as `talentflow_app`. In Compose the API relies on the `migrate` service; `create_all` stays only for SQLite tests.
- Pooled connections must never carry one request's tenant into another. Only transaction-local settings are allowed.
- New secrets, by name only: `POSTGRES_APP_PASSWORD`, `POSTGRES_WORKER_PASSWORD`, `POSTGRES_MIGRATOR_PASSWORD`. New settings: `WORKER_DATABASE_URL`, `MIGRATION_DATABASE_URL`. `DATABASE_URL` becomes the app role's URL. Local defaults are development-only placeholders, as today.
- `ruff format --check`, `ruff check`, `python -m pytest` with coverage ≥ 85%, `alembic upgrade head` in CI.

## Risks

- **Bypass roles are broad.** Every worker can still read across tenants. A bug in a worker is not contained by RLS. Mitigation: the registry, the logged connections and the follow-up in decision 2. This is documented in ADR 013 as an accepted residual risk.
- **`users` is not covered** (decision 4). The app role can read any user row. Users hold names and emails.
- **Silent empty results.** A forgotten tenant context shows up as "no data", not as an error, which can hide bugs. Mitigation: AC4 asserts the context on the request path; tests on Postgres use the app role.
- **Ownership change in an existing database.** Existing local volumes have tables owned by `talentflow`. The migration must reassign ownership or the runbook must say to recreate the volume. The plan has to pick one and test it.
- **Performance.** Policies add a predicate to every query. Bad plans are possible where `tenant_id` is not the leading index column. AC8 measures this.
- **SQLite tests do not exercise RLS.** Isolation is proven only by the Postgres integration tests, which CI already runs.

## Open questions

- Confirm or change proposed decisions 1–5 above — owner: duthaho.

## Rollout and rollback

- **Rollout:** one migration creates the roles' grants, the `SECURITY DEFINER` lookup function and the policies. The Compose Postgres init script creates the three login roles. The API switches `DATABASE_URL` to `talentflow_app` and the workers move to `WORKER_DATABASE_URL`. CI does the same.
- **Rollback, fast:** point `DATABASE_URL` back at the migrator role (it has `BYPASSRLS`). Policies stay but no longer filter the API. No data change is needed.
- **Rollback, full:** `alembic downgrade -1` disables RLS and drops the policies and the function. Roles can stay; they do no harm.

## Plan

(added at the `plan` step: design summary or link, test plan, threat model, sub-issues by stage)
