# DUTH-67: Postgres Row-Level Security for tenant isolation

## Context and problem

TalentFlow is multi-tenant. Today every tenant boundary is an application predicate: repositories add `WHERE tenant_id = :actor_tenant`, and the tenant comes from `resolve_actor` (`app/modules/identity/security.py`), which reads it from the JWT `tenant_id` claim or, in header mode, from `X-Tenant-Id`, then checks the membership. One missing predicate in any of the ~90 files that touch `tenant_id` would leak another tenant's candidates, offers or audit trail. Nothing in the database stops it.

Stage 7 of DUTH-43 adds Row-Level Security (RLS) as defense in depth: the database itself refuses cross-tenant rows even when the application forgets the predicate. DUTH-68 (PII encryption) builds on the session and tenant context introduced here, so this contract has to be settled first.

State of `main` at `e2e2d02`:

- One Postgres role, `talentflow`, owns every table and is used by the API, by all workers, by `alembic upgrade head` (the `migrate` service) and by `scripts/seed_demo.py`. It is the `POSTGRES_USER` of the container, so it is a superuser. Superusers always bypass RLS.
- `DATABASE_URL` is the only database setting (`app/shared/settings.py`). The API builds one engine in `create_app` (`app/main.py`). Each worker builds its own through `build_session_factory(settings.database_url)` (`app/workers/*.py`, `app/modules/notifications/application/run_*.py`).
- The request session (`get_session`, `app/shared/database.py`) and the actor are separate dependencies. `resolve_actor` opens its own short session to check the membership.
- 31 mapped tables. 29 have a non-null `tenant_id`, including `audit_chain_heads` from DUTH-70. `tenants` and `users` are global.
- The tamper-evident audit chain (DUTH-70, ADR 013) appends inside the writer's transaction. It locks and upserts the tenant's row in `audit_chain_heads` (`app/modules/audit/infrastructure/chain.py`). The `audit_verify` worker reads every tenant's chain (`app/workers/audit_verify.py`).
- API paths that run before a tenant is known: the public careers routes resolve `tenants.slug` (`app/api/public_careers_router.py`), and the iCal feed `GET /v1/calendar-feeds/{token}.ics` finds the subscription by its token alone (`app/api/calendar_router.py`).
- Unit and API tests run on SQLite. Postgres-backed integration tests are env-gated (`ONBOARDING_TEST_DATABASE_URL`, `DUTH59_TEST_POSTGRES_URL`), and CI runs them against a `postgres:17` service after `alembic upgrade head`.
- In non-production, `create_app` runs `Base.metadata.create_all` at startup.

## Decisions from the requester (duthaho, on this issue, 2026-12-04)

Phương-CTO proposed five defaults on the issue. duthaho accepted all five unchanged.

1. **Three login roles, least privilege.**
   - `talentflow_migrator` owns the schema and runs Alembic and the seed. `NOSUPERUSER`, `BYPASSRLS`. It is never used by a long-running process.
   - `talentflow_app` is used by the API only. `NOSUPERUSER`, `NOBYPASSRLS`, not a table owner. It has DML on application tables and no DDL.
   - `talentflow_worker` is used by the background workers. `NOSUPERUSER`, `BYPASSRLS`, not a table owner, DML only. This is the "explicit bypass role" of AC2.
   - Every tenant-owned table has `ENABLE` **and** `FORCE ROW LEVEL SECURITY`, so even the owner is filtered unless it has `BYPASSRLS`.
   - The `postgres` superuser is only used by the container init script that creates the roles.
2. **Per-worker bypass, not per-message tenant context.** Workers keep reading across tenants (the outbox relay, webhook dispatcher and retention sweep are cross-tenant by nature). Running every worker per tenant is a larger redesign, so it is left as a follow-up.
3. **"Audited bypass" means four checkable things,** not a row in `audit_events` per query:
   - a single registry, `DatabaseRole` in `app/shared/database.py`, names which entry points may open a bypass engine;
   - an architecture test fails if anything under `app/api/` or the request path builds an engine from the worker or migrator URL;
   - every bypass engine sets `application_name=talentflow-<worker>` and logs one structured `db.bypass_engine_opened` event at startup;
   - Postgres in Compose runs with `log_connections=on`, so every bypass connection is in the database log with its role and application name.
4. **`tenants` and `users` stay without RLS in this issue.** They have no `tenant_id`. `users` is the identity directory shared across tenants. A membership-based policy on `users` is a follow-up and is listed as a residual risk.
5. **Performance budget.** The k6 harness only arrives in stage 9 (DUTH-76). This issue adds a repeatable benchmark script instead, with a **p95 regression budget of 10%** on the measured queries.

## Goals

- A query run by the API role that has no tenant predicate returns only rows of the request's tenant, and a write with another tenant's `tenant_id` is rejected.
- The tenant context is set per transaction, in exactly one place, and is fail-closed: with no tenant set, tenant-owned tables return no rows.
- Every process that can see across tenants does so through a named, registered, logged role.
- The performance cost is measured, written down and inside the budget.
- ADR 016 explains the role model, the session context, the bypass rules and the trade-offs, so the pattern can be taught.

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

- **AC1 (isolation without the repository).** Given two tenants A and B with rows in every tenant-owned table, when a test opens a `talentflow_app` session with tenant context A and runs a raw `SELECT * FROM <table>` without a tenant predicate, then it gets only A's rows, for every tenant-owned table. The test enumerates the tables from the metadata (29 on `main` today) instead of using a fixed list, so a new tenant-owned table without a policy fails it.
- **AC2 (writes).** Given tenant context A, when the app role inserts or updates a row to `tenant_id = B`, then Postgres rejects it (`WITH CHECK` violation) and the API turns it into a 500 problem+json without leaking B's id.
- **AC3 (fail-closed).** Given an app-role session with no tenant context, when it selects from any tenant-owned table, then it gets zero rows. Given a tenant context set in one transaction, when the next transaction on the same pooled connection runs, then the context is gone (`set_config(..., is_local => true)`).
- **AC4 (request path).** Given an authenticated request, the request session and the session `resolve_actor` uses both carry the actor's tenant before their first tenant-owned query. A test proves it by calling an existing endpoint through the app role on Postgres and asserting `current_setting('app.tenant_id')` inside the transaction.
- **AC4a (audit chain under RLS).** Given tenant context A on the app role, when an audit event is appended, then the lock and upsert on A's `audit_chain_heads` row succeed and the chain verifies. In the same session, `SELECT … FOR UPDATE` on B's chain head returns no row and an upsert for B is rejected by `WITH CHECK`. The `audit_verify` worker still verifies every tenant through the worker role.
- **AC5 (pre-tenant paths).** The public careers routes resolve `tenants.slug` (which has no RLS), then set `app.tenant_id` to that tenant before they read requisitions or write the application. Listing requisitions and accepting applications for a slug keep working. The iCal feed still serves a valid token. The feed resolves the token to its tenant through a narrow `SECURITY DEFINER` function that returns only the tenant id for a token hash, then sets the context. A wrong token still returns 404.
- **AC6 (explicit, audited bypass).** Given the role registry, the API engine connects as `talentflow_app` and each worker as `talentflow_worker`. The architecture test fails if `app/api/**` or `app/modules/*/api` imports the worker or migrator URL. Each worker logs `db.bypass_engine_opened` with its name once at startup. `log_connections=on` in Compose shows the role and `application_name` per connection. The roles' attributes (`BYPASSRLS`, `NOSUPERUSER`, ownership) are asserted by an integration test against `pg_roles`.
- **AC7 (migrations).** Given an empty database, when `alembic upgrade head` runs as `talentflow_migrator`, then all policies exist and `alembic downgrade -1` removes them cleanly. The migration is expand-only: it adds policies and grants, and drops no column.
- **AC8 (performance).** A benchmark script (`scripts/bench_rls.py`) seeds 10 tenants × 2,000 candidate cases with interviews, offers and audit events, then measures p50/p95 over 200 runs of five representative reads: pipeline board list, candidate detail with timeline, interview list, offer approval inbox, and reporting funnel. It runs once as the owner without RLS and once as the app role with RLS. The p95 regression is ≤ 10% for each query. Results and `EXPLAIN` excerpts showing the `tenant_id` index is still used are committed to `docs/performance/DUTH-67-rls.md`.
- **AC9 (stack still works).** `docker compose up` plus the seed step gives the same working login and hiring flow, and the existing Playwright E2E passes against it.
- **AC10 (docs).** ADR 016 "Row-Level Security for tenant isolation" is added. The README pattern catalog gets a row. `docs/architecture.md` and the backup/restore runbook name the three roles. New env names are listed by name only.

## Constraints

- PostgreSQL 17 (Compose and CI). Policies use `current_setting('app.tenant_id', true)`. A missing or empty setting must compare as no match, never as "all tenants".
- The domain and application layers stay framework-free (`tests/architecture`). The tenant context is set in infrastructure (session factory / dependency), not in handlers.
- Schema changes go through Alembic, expand/contract compatible. `create_all` at startup cannot run as `talentflow_app`. In Compose the API relies on the `migrate` service; `create_all` stays only for SQLite tests.
- Pooled connections must never carry one request's tenant into another. Only transaction-local settings are allowed.
- New secrets, by name only: `POSTGRES_APP_PASSWORD`, `POSTGRES_WORKER_PASSWORD`, `POSTGRES_MIGRATOR_PASSWORD`. New settings: `WORKER_DATABASE_URL`, `MIGRATION_DATABASE_URL`. `DATABASE_URL` becomes the app role's URL. Local defaults are development-only placeholders, as today.
- `ruff format --check`, `ruff check`, `python -m pytest` with coverage ≥ 85%, `alembic upgrade head` in CI.

## Risks

- **Bypass roles are broad.** Every worker can still read across tenants. A bug in a worker is not contained by RLS. Mitigation: the registry, the logged connections and the follow-up in decision 2. This is documented in ADR 016 as an accepted residual risk.
- **`users` is not covered** (decision 4). The app role can read any user row. Users hold names and emails.
- **Silent empty results.** A forgotten tenant context shows up as "no data", not as an error, which can hide bugs. Mitigation: AC4 asserts the context on the request path; tests on Postgres use the app role.
- **Ownership change in an existing database.** Existing local volumes have tables owned by `talentflow`. The migration must reassign ownership or the runbook must say to recreate the volume. The plan must close this choice and test it.
- **Security-sensitive scope: flag for Hoàng-Security at `plan`.** The review covers the role attributes, the bypass registry and the `SECURITY DEFINER` function. The function needs a pinned `search_path` and `EXECUTE` granted only to `talentflow_app`. It also covers the handling of the new secrets.
- **Performance.** Policies add a predicate to every query. Bad plans are possible where `tenant_id` is not the leading index column. AC8 measures this.
- **SQLite tests do not exercise RLS.** Isolation is proven only by the Postgres integration tests, which CI already runs.

## Open questions

None. Decisions 1–5 were accepted by duthaho on 2026-12-04.

## Rollout and rollback

- **Rollout:** one migration creates the roles' grants, the `SECURITY DEFINER` lookup function and the policies. The Compose Postgres init script creates the three login roles. The API switches `DATABASE_URL` to `talentflow_app` and the workers move to `WORKER_DATABASE_URL`. CI does the same.
- **Rollback, fast:** `ALTER ROLE talentflow_app BYPASSRLS`, run as the `postgres` superuser. Policies stay but no longer filter the API, and the API keeps no DDL rights. No data change or redeploy is needed. Undo it with `ALTER ROLE talentflow_app NOBYPASSRLS`. The migrator is not used as a runtime role, not even in an emergency (decision 1).
- **Rollback, full:** `alembic downgrade -1` disables RLS and drops the policies and the function. Roles can stay; they do no harm.

## Plan

Inputs, all posted on DUTH-67 on 2026-12-04: Đông-SA (technical design), Hoàng-Security (threat model, blockers B1–B7), Diễm-QA (test plan). This section is the binding summary. The full tables live in those comments.

### Design summary

- **Roles: a bootstrap script, not Alembic.** `infra/postgres/bootstrap-roles.sql` is idempotent. It runs as the `postgres` superuser through `psql` with the passwords passed as psql variables. It runs `CREATE ROLE … IF NOT EXISTS` and then always `ALTER ROLE …`, so attribute drift is corrected on every run. It also revokes `CREATE` on `public` from `PUBLIC`.
  - **Compose:** a one-shot `db-bootstrap` service runs it on every `up`, and `migrate` and `seed` wait for it. This replaces the "init script" wording under Rollout: `docker-entrypoint-initdb.d` runs only on an empty volume and would never fix drift.
  - **CI:** runs the same file after checkout, twice, to prove it is idempotent.
- **Grants: in the Alembic migration**, run as the migrator.
  - The app and worker roles get only `SELECT, INSERT, UPDATE, DELETE` and `USAGE` on sequences. They never get `TRUNCATE`, `REFERENCES` or `TRIGGER`.
  - `ALTER DEFAULT PRIVILEGES FOR ROLE talentflow_migrator` gives future tables the same narrow grant.
  - Both runtime roles lose access to `alembic_version`.
- **One URL per process (B3).**
  - The shared `&runtime_environment` anchor in Compose is split.
  - `api` gets only `DATABASE_URL`, which is the app role.
  - Workers get only `WORKER_DATABASE_URL`.
  - `migrate` and `seed` get only `MIGRATION_DATABASE_URL`. `migrations/env.py` and `scripts/seed_demo.py` read it.
  - The API `Settings` class does not define the worker or migrator URL at all.
  - `create_all` at startup runs only on SQLite.
- **Table ownership: recreate the volume.** Đông-SA and Hoàng-Security both chose this; it closes the choice left open in Risks.
  - A migration running as the migrator cannot reassign ownership away from the old `talentflow` superuser.
  - No non-local database exists.
  - The runbook says `docker compose down -v`, then up and seed.
  - `db-bootstrap` fails fast with that instruction on an old volume. An old volume is one where it cannot log in as `postgres`, or where an object in `public` is not owned by `talentflow_migrator`.
  - Backup and restore use `pg_restore --no-owner --role=talentflow_migrator`.
- **Policy template, applied to all 29 tables.**
  - `public.app_current_tenant()` returns `NULLIF(current_setting('app.tenant_id', true), '')`. It is an inlinable `STABLE` SQL function.
  - Each table gets `ENABLE` and `FORCE ROW LEVEL SECURITY`, plus `CREATE POLICY tenant_isolation … FOR ALL TO talentflow_app USING (tenant_id = app_current_tenant()) WITH CHECK (same)`.
  - The migration lists the tables explicitly; it does not import metadata. A guard test walks the metadata and requires a policy on every table that has `tenant_id`.
- **Tenant context: `app/shared/tenant_context.py`, infrastructure only.**
  - An `after_begin` listener on the API `sessionmaker` runs only on Postgres. It runs `SELECT set_config('app.tenant_id', :t, true)` with a bound parameter on every transaction. An empty `:t` means fail-closed.
  - The only way to set the tenant is `bind_tenant(session, tenant_id)`. Grep or architecture tests forbid any other `set_config`/`SET app.` (B5, B6).
  - **Reconciled with B7:** `resolve_actor` binds the *claimed* tenant only on its own short membership-check session. It sets `request.state.tenant_id` **only after the membership check succeeds**, from the validated `ActorContext`. The request session reads the tenant lazily from `request.state`, so a request without a verified actor runs with `''` and sees nothing. The tenant id is validated against the tenant-id format before it is bound.
- **Pre-tenant paths.**
  - **Careers:** `tenant_or_404` reads `tenants`, which has no RLS, then calls `bind_tenant`.
  - **iCal feed:** calls `public.calendar_feed_tenant(p_token_hash text) RETURNS text` (`SECURITY DEFINER`, `SET search_path = pg_catalog, pg_temp`, owned by the migrator). It contains one schema-qualified static `SELECT` with `revoked_at IS NULL AND expires_at > now()`. `EXECUTE` is revoked from `PUBLIC` and granted only to `talentflow_app` (B4).
  - After the lookup, the route binds the tenant and reads the subscription again under RLS. A `None` result returns 404.
- **Bypass registry and signals.**
  - `DatabaseRole` is a closed enum, and `build_session_factory` requires a role.
  - Each worker engine sets `application_name=talentflow-<worker>` and logs `db.bypass_engine_opened {role, worker, application_name}` once, never the URL.
  - Postgres runs with `log_connections=on`. ADR 016 states that the *role* is the audit identity and `application_name` is only a label.
- **Startup guards.**
  - The API refuses to start if `current_user` is a superuser (B2).
  - It logs `db.app_role_bypasses_rls` as a warning and exports a gauge when the app role has `BYPASSRLS`. This makes the fast-rollback state visible without breaking it.
  - The production settings validator rejects three things: a `DATABASE_URL` whose user is not the app role, placeholder passwords, and the same URL used for app and worker.
- **Errors.** SQLSTATE `42501` maps to a generic 500 problem+json that does not echo the other tenant's id (AC2).
- **Advisory lock on `audit_chain_heads`.** This was Đông-SA's open question. Hoàng-Security already rated it low and accepted it: only an attacker-chosen tenant could reach another tenant's lock key, and B7 rules that out. No extra guard. Recorded in ADR 016.

### Threat model: merge blockers checked at `security_review`

| # | Control | Proving test |
|---|---|---|
| B1 | The app and worker roles are `NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION` and have no role memberships. They own nothing, have no `CREATE` on schemas, and have DML only, with no `TRUNCATE`. Default privileges cover new tables. | Postgres integration test on `pg_roles`, `pg_auth_members`, ownership and `has_*_privilege`. |
| B2 | No runtime service, seed or CI test connects as a superuser. The volume guard is in place. The API refuses to start as a superuser. | A role smoke check per service in Compose and CI, plus a guard step that must exit 1. |
| B3 | Env is split per service. The API has no bypass URL. | A pytest that parses both Compose files, plus the AC6 import test. |
| B4 | The function pins `search_path`, schema-qualifies its names and grants `EXECUTE` only to the app role. | Integration test on `proconfig`, `prosecdef` and `has_function_privilege`. |
| B5 | The context is transaction-local and set only in `after_begin`. | Reuse of one pooled connection (pool size 1, same backend PID), plus the grep test. |
| B6 | The `set_config` value is bound as a parameter and its format is validated. | An injection-string unit test and a parameter-capture test. |
| B7 | The request tenant comes only from the validated actor. | In header mode, `X-Tenant-Id: B` from a member of A gets 403, and statement capture shows no query with tenant B outside the membership check. |

Accepted residual risks, recorded in ADR 016:
- the worker bypass is broad (decision 2);
- `users` has no RLS (decision 4);
- SQL injection in the API could call `set_config`;
- the advisory lock key is not covered by RLS.

Follow-ups, not blocking: `log_connections` and the role split in the OpenTofu parameter group; RLS on `users`; per-tenant workers.

### Test plan (Diễm-QA)

- **Database setup:** Postgres 17 migrated with Alembic, never `create_all`. The bootstrap runs as the admin. Setup, seed and cleanup run as the migrator. API and isolation assertions use real `talentflow_app` connections, and worker assertions use real `talentflow_worker` connections. No test simulates a role through the superuser.
- **Fixtures:** tenants A and B get sentinel rows in **every** tenant-owned table. A table found in the metadata without a fixture builder fails the suite; it does not pass vacuously.
- **CI:** a required RLS suite in `quality-and-migrations` on every PR and push. It must be collected and must run with no skips. A missing URL, the wrong role or a SQLite fallback fails the job.
  - Existing env-gated fixtures (`ONBOARDING_TEST_DATABASE_URL`, `DUTH59_TEST_POSTGRES_URL`, the audit fallback, webhook, publication and careers) are split. Setup uses the migrator URL and runtime uses the matching role.
  - `verify_onboarding.sh`, container-smoke and the Compose E2E route each service to its role.
- **Mapping from criteria to tests:**
  - **Postgres integration:** AC1 (parametrized from metadata), AC2 (SQLSTATE `42501`, plus a test-only write fault through an API endpoint), AC3 (pool of size 1, same backend PID), AC4a (`append_audit`, `FOR UPDATE`, explicit `ON CONFLICT` against B, `audit_verify` through the worker role).
  - **API integration:** AC4 (JWT and header modes, a non-member gets 403, the JWT tenant wins over the header) and AC5 (careers per slug, iCal valid/unknown/revoked/expired, function grants).
  - **Architecture and integration:** AC6.
  - **Migration test in a disposable database:** AC7 (up, inspect, seed, down, re-up; expand-only diff; fresh-volume path).
  - **Playwright:** AC9 (the existing `hiring-e2e` job, with roles routed per service).
  - **Docs review plus a restore drill:** AC10.
- **AC8 benchmark:** this is not part of per-PR CI.
  - `uv run python scripts/bench_rls.py` runs on an isolated Postgres 17 before acceptance, and again when policies or indexes change.
  - Results are first validated as equal between the two runs.
  - Warm-up runs separately, the run order alternates, and there are 200 measured runs per query per role.
  - p95 delta ≤ 10% for each of the five reads.
  - The results doc records `EXPLAIN (ANALYZE, BUFFERS)` output and the environment.
  - A CI job that can be dispatched manually may reproduce it. A result above 10% blocks acceptance; the fix is not to rerun until it passes.

### Sub-issues by stage

Both slices are for Quốc-BE. Each goes through `code_review → security_review (Hoàng-Security, B1–B7) → qa (Diễm-QA)`. They run serially, and each branches from the latest `main`.

**Stage 1: DUTH-67A "Least-privilege Postgres roles and audited worker bypass"** (`todo`)
- **Goal:** the API, workers, migrations, seed and CI each connect as their own non-superuser role, and every bypass is registered and logged. RLS is not enabled yet, so behaviour does not change.
- **Scope:**
  - the bootstrap script and the `db-bootstrap` service;
  - Postgres runs as the `postgres` superuser, with `log_connections`;
  - the env split and the three URL settings;
  - the grants migration with default privileges;
  - the `DatabaseRole` registry, worker `application_name` and `db.bypass_engine_opened`;
  - the startup and production-settings guards;
  - the volume guard and the runbook (recreate the volume, `pg_restore --no-owner`);
  - the CI role routing and the fixture split;
  - `create_all` only on SQLite.
- **Acceptance:**
  - spec AC6 and AC9, and the grants and role part of AC7;
  - B1, B2 and B3;
  - the existing suite and the Playwright E2E stay green, with the API running as `talentflow_app`.
- **Depends on:** nothing. It is the first stage.

**Stage 2: DUTH-67B "Row-level security policies and per-transaction tenant context"** (`backlog`)
- **Goal:** queries on the app role see only the request's tenant, even without the application predicate.
- **Scope:**
  - `app_current_tenant()` and the policies on all 29 tables;
  - `tenant_context.py` (the `after_begin` listener, `bind_tenant`) and the B7-safe wiring in `resolve_actor`;
  - the careers and iCal paths and `calendar_feed_tenant`;
  - the `42501` → 500 mapping;
  - the isolation suite and the metadata guard test;
  - `scripts/bench_rls.py` and `docs/performance/DUTH-67-rls.md`;
  - ADR 016, the README catalog row and `docs/architecture.md`.
- **Acceptance:**
  - spec AC1–AC5, AC4a and AC8, the policies part of AC7, and AC10;
  - B4, B5, B6 and B7;
  - `alembic downgrade -1` removes the policies and the function.
- **Depends on:** DUTH-67A merged, because the policies target `talentflow_app` and the tests need real role connections.

After DUTH-67B merges, DUTH-68 (PII encryption) can start. It builds on `tenant_context.py`.
