# ADR 016: Row-Level Security for tenant isolation

Status: accepted (DUTH-67 approved plan). Implementation: DUTH-210 and DUTH-211.

## Context

Application predicates remain the primary tenant boundary. PostgreSQL must also
contain a missing predicate or a cross-tenant write. SQLite has no RLS and only
exercises the application predicates.

## Decision

The bootstrap script provisions three nonsuperuser login roles. The migrator owns
the schema and has BYPASSRLS; the worker has BYPASSRLS and DML only; the API uses
`talentflow_app`, with DML only, no ownership, no role membership and NOBYPASSRLS.
Runtime roles have no TRUNCATE, REFERENCES, TRIGGER or DDL rights. API containers
receive only DATABASE_URL, workers only WORKER_DATABASE_URL, and migrations/seed
only MIGRATION_DATABASE_URL. Cluster roles are never created by Alembic.

Migration `d211a001` enables and forces RLS on the explicit inventory of 29 tenant
tables, including `audit_chain_heads`. One FOR ALL policy targets the app role,
with identical USING and WITH CHECK predicates:
`tenant_id = public.app_current_tenant()`. The inlinable STABLE SQL function
returns `NULLIF(current_setting('app.tenant_id', true), '')`. Missing and empty
context match no rows; other non-bypass roles have no matching policy.

`app/shared/tenant_context.py` owns the setter. The API sessionmaker runs its
`after_begin` hook for every PostgreSQL transaction, using bound parameters and
`set_config(..., true)`. This also rebinds after an in-request commit. There is
no session-level setting to survive pool reuse. `bind_tenant` validates the
existing String(36) tenant key (1–36 ASCII alphanumeric, underscore or hyphen).
UUIDs and existing synthetic tenant keys fit this grammar. A bind that differs
from the verified request tenant raises before changing session state or SQL
context; the verified request tenant takes precedence at transaction start.

The membership session binds the claimed tenant before its query. Only a
successful membership check produces an ActorContext and sets request.state's
tenant; the request session reads that value lazily. Raw headers never populate
request state. Failed authentication therefore leaves request sessions empty.

Public careers resolve the global tenant slug and bind before the first
retention/requisition read, including anonymous application submission.
`tenant_or_404` is the careers bind site; repository `tenant()` reads never
change the context. Honeypot submissions return before any tenant lookup. New-tenant
bootstrap binds only the database-generated tenant ID after inserting the global
tenant, before its first membership and audit write. This preserves the existing
bootstrap endpoint without trusting a supplied tenant ID.

Calendar feeds hash their token and call `public.calendar_feed_tenant(text)`.
This is the only SECURITY DEFINER function, owned by the migrator, with pinned
`search_path = pg_catalog, pg_temp`, a static schema-qualified SELECT, and
EXECUTE revoked from PUBLIC and granted only to the app. It returns only the
tenant for an unrevoked, unexpired hash. A miss is 404. A hit is bound before the
ordinary subscription and interview reads, which remain subject to RLS.

Database permission errors (SQLSTATE 42501) follow the existing generic 500
`application/problem+json` handler; SQL, parameters and tenant identifiers are
never included in the response.

Worker bypass is restricted to the DatabaseRole/DatabaseWorker registry. Every
worker engine logs `db.bypass_engine_opened` once and labels its connections.
**The PostgreSQL role is the audit identity; application_name is only an
operator label and can be set by clients.** The verifier uses the worker role to
verify every tenant's audit chain.

## Accepted residual risks

- Worker credentials permit reads and writes across tenants; a worker bug is not
  contained by RLS. Per-tenant workers are future work.
- Global `users` has no tenant column or RLS; names and emails remain visible to
  the app role. Membership-based directory protection is future work.
- SQL injection could call set_config and choose another context. Bound queries
  and application predicates remain necessary; this GUC is not an authentication
  mechanism.
- Audit advisory locks are outside RLS and a chosen key could stall another
  tenant. Membership validation controls the normal append key; the residual
  denial-of-service risk was accepted in the approved threat model.

## Verification and rollback

The required PostgreSQL suite seeds every metadata-discovered tenant table,
checks policy flags, predicate-free reads, writes, pooling, membership/request
context, audit heads and lookup privileges. A new table without a fixture fails.
CI must supply real role connections; missing PostgreSQL fails the RLS suite.
The AC8 benchmark is manual and records per-query p50/p95 and plans in
`docs/performance/DUTH-67-rls.md`; any p95 regression over 10% blocks acceptance.

Migration `d211a002` adds `offers(tenant_id, status, id)` so a tenant/status inbox
can read in cursor order and stop at its limit. The production offer-list query
filters this table directly. The benchmark's joined query may still prefer a hash
join and sort; index availability does not force a plan. This benefits both roles
and does not change the RLS function or policies. Diagnostic candidate covering
indexes were not selected and are not shipped. See the performance report for
the measured result rather than attributing a budget change to an index blindly.

`alembic downgrade -1` at `d211a002` removes only this index and retains RLS.
`alembic downgrade d210a001` drops the policies and functions and disables RLS without
changing rows or columns. Full rollback also restores the previous API release:
the new calendar adapter requires the lookup function. Apply the migration before
starting this API release. Re-upgrade restores it. Stage-1 role/grant settings
remain. Emergency BYPASSRLS on the app role is a human operational decision; the
startup/readiness gauge and warning expose that state. See the backup/restore
runbook for role bootstrap and the existing-volume reset requirement.
