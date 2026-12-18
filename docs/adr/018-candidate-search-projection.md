# ADR 018: Non-PII candidate search projection

Status: Accepted (DUTH-66 plan; implementation DUTH-272)

Postgres remains authoritative. An event-fed OpenSearch read projection provides
requisition text and workflow facets. Names, email, consent, feedback comments,
blind indexes, ciphertext and wrapped keys never enter its documents. Search API
and frontend delivery follow separately in DUTH-273 and DUTH-274.

The domain document and strict mapping implement exactly the indexed-fields table
in `docs/specs/DUTH-66.md`. The reader selects allowed columns explicitly, under
an APP-role `REPEATABLE READ READ ONLY` snapshot with transaction-local tenant
context. It never calls a key service. Startup rejects superuser/BYPASSRLS roles.
The event selects a tenant context and case to re-read; the row supplies the
document tenant. Missing, invisible and anonymized cases trigger a tenant-guarded,
routed delete. Offer approval events without a case ID resolve the offer under
the same snapshot. Unknown bound event types are acknowledged as ignored.

We use one shared index with tenant routing; index-per-tenant would grow cluster
state with tenant count. Every future query must require the caller's tenant and
hydrate IDs through Postgres RLS (DUTH-273). A process-wide advisory lock permits
one live projector, which re-reads current state on duplicate/reordered events.
No inbox or database migration is needed. The lock connection is checked before
each consumer batch and its loss terminates the projector.

Rebuilds have a separate advisory lock. `candidates` reads one index;
`candidates-sync` records concrete write targets. An OpenSearch write alias cannot
fan out writes: the projector explicitly resolves members **after** its snapshot
and writes to each. New rebuild indices join before create-only bulk loading.
Conflicts mean live state already won; every other bulk failure aborts. A refreshed
index-ID scan followed by a new Postgres snapshot reconciles erasures that raced
stale creates. One atomic alias action changes the read target and records
`candidates-previous`. Both live and previous remain in sync, including deletions.
The previous alias lets startup cleanup distinguish retained rollback state from
an orphaned failed build. Mappings are never changed in place; writers restrict
fields to each target's mapping. See the barrier-controlled acceptance tests.

`opensearch-py==3.2.0` (Apache-2.0) supplies the supported client, bulk and scan
helpers. Compose pins OpenSearch 3.10.1, single node, 512 MB heap. Client credentials
are `OPENSEARCH_USERNAME` and `OPENSEARCH_PASSWORD`; TLS certificate verification
defaults on. Production refuses anonymous HTTP and disabled TLS verification.
Client/transport logs are fixed at WARNING; no body/span instrumentation is added.
Index slowlogs remain disabled. DUTH-273 owns query and span redaction checks.

The local showcase deliberately disables the security/demo plugins and binds the
host port to loopback, with CORS disabled and no Dashboards. A local process or a
DNS-rebinding page can tamper with the index. The non-PII boundary limits exposure;
future API hydration under RLS prevents disclosure from a tampered tenant value.
Wrong/missing results remain a residual risk, recoverable by rebuild. This is not
a deployment security configuration. Authenticated/verified transport must be
configured for deployed environments.

DUTH-72 must re-run the threat model **before populating `skills`**: resume text
can introduce PII. Until then skills is always empty. The projection lag histogram,
queue/DLQ depth and outcomes support recovery decisions. A stale-hit counter is
registered here; DUTH-273 increments it when hydration drops a hit.

Verification: `scripts/verify_search.sh` runs real-service acceptance without
skipped cases, plus unit and architecture tests. It uses disposable roles,
migrated schemas, synthetic encrypted PII canaries, rebuild barriers and a warmed
100-event broker workload. Local-auth exception and mandatory controls are traced
in `docs/specs/DUTH-66.md`. Operations: `docs/runbooks/candidate-search.md`.

Reference: [OpenSearch atomic alias operations](https://docs.opensearch.org/latest/api-reference/alias/aliases-api/).
