# ADR 013: Per-tenant tamper-evident audit chains

Status: Accepted for DUTH-70 implementation; integrity review required.

## Decision and threat model

Keep audit records and a separate `audit_chain_heads` checkpoint in PostgreSQL.
Every application audit writer calls `append_audit` in the business transaction.
It acquires `pg_advisory_xact_lock(hashtextextended('audit-chain:' || tenant_id, 0))`
before reading or creating the head. The transaction retains the lock until
commit or rollback. Hash collisions only serialize unrelated tenants; they cannot
link their chains. The shared function never commits or flushes unrelated ORM
state. Flush a newly created tenant before appending its first event.

A committed append updates the checkpoint and inserts the event atomically.
Sequences start at 1, have no gaps, and are unique within a tenant. Multiple
appends without autoflush use the immediately updated checkpoint. Rollbacks
restore both the checkpoint and sequence allocation. SQLite supports functional
tests; PostgreSQL is the concurrency contract.

This detects accidental changes and edits/deletions made without coordinating a
rewrite of the chain and checkpoint. It does not prevent tampering. An actor who
can rewrite all subsequent hashes and the checkpoint can conceal changes.
Deleting recent rows, including every row, is detectable while their checkpoint
survives. Deleting both all tenant events and their checkpoint is indistinguishable
from a tenant with no events. Deleting a tenant intentionally cascades both.
There is no external anchoring, signing or protection against an application or
database administrator who can perform a coordinated rewrite. Chain fields are
not exposed through the audit API. RLS is handled separately by DUTH-67.

## Hash format v1

Genesis is exactly 64 ASCII zeroes. Each hash is the lowercase hexadecimal SHA-256
digest of these bytes:

```
UTF8(prev_hash + compact_json_array)
```

There is no separator between the 64-character previous digest and the opening
`[` of the JSON array. The array's fixed field order is:

```
[id, tenant_id, seq, actor_id, action, aggregate_type, aggregate_id,
 correlation_id, metadata_json, created_at]
```

`seq` is a JSON integer; other scalar fields are JSON strings. `prev_hash` is
prepended and `hash` itself is excluded. Timestamps use UTC ISO 8601 with exactly
six fractional digits and the explicit `+00:00` offset, for example
`2026-01-01T00:00:00.000000+00:00`. Legacy timezone-naive timestamps mean UTC.

JSON has no optional whitespace and uses comma/colon separators. Object keys
(including nested metadata) are sorted by Unicode code point. Strings use ASCII
JSON escapes (`ensure_ascii=True`, including surrogate pairs for non-BMP
characters); no Unicode normalization is applied. JSON booleans/null are lowercase.
Non-finite numbers are rejected. Numeric formatting follows Python 3.13
`json.dumps`, including its shortest float representation (retain `.0` for
integral floats). Independent implementations must reproduce those numeric and
escaping rules rather than reformat JSON or use locale-specific values.

The reference expression is:

```python
payload = json.dumps(
    values, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False
)
digest = hashlib.sha256((prev_hash + payload).encode("utf-8")).hexdigest()
```

See `test_hash_format_vector` for an independently specified byte fixture.

## Verification and operations

Run against the same database as the app:

```sh
uv run python -m app.workers.audit_verify
uv run python -m app.workers.audit_verify --tenant TENANT_ID
make audit-verify
```

No new environment variables or secrets are needed; `DATABASE_URL` selects the
database. The verifier reads rows and checkpoints in one repeatable-read snapshot
on PostgreSQL, so live concurrent appends cannot cause false truncation reports.
It exits 0 when intact, 1 for broken chains, and reports each affected tenant's
first bad sequence and category. It checks both event and checkpoint tenant IDs,
so removal of every event is still discovered. A tenant with no history is intact.

An edited field/metadata yields `modified`. Missing sequences yield `deleted
(sequence gap)`; an inconsistent previous digest yields `deleted or relinked`
(the available evidence cannot distinguish a deletion from a modified link).
A checkpoint ahead of the rows yields `truncated at the head`. Missing or
inconsistent checkpoints are reported as modified. Database/connection errors
also cause nonzero exit. Output contains tenant IDs/sequences, never event
payloads or actor PII. Investigate and restore from trusted evidence; verification
does not repair or silently rehash a damaged chain.

## Rollout and rollback

`d70a001` expands the table with nullable fields and adds the checkpoint table;
old writers can continue at this revision. Before `d70a002`, stop all API and
worker writers. The contract migration locks `audit_events` on PostgreSQL,
backfills existing events in `(created_at, id)` order within each tenant, stores
each head, and enforces non-null fields, positive sequences and tenant/sequence
uniqueness. Then start only the updated app/worker versions. Do not run mixed old
and new writers: old versions cannot populate chain fields. This is a coordinated
local-stack rollout; a zero-downtime mixed-version bridge is outside this scope.

Backfill establishes a baseline of existing data; it cannot validate history
before chaining. Its hash implementation is frozen in the migration. Large
histories require a maintenance window (exclusive audit-table lock and row
updates); size that window before using this outside the local showcase.

Rollback stops writers, deploys the old app, and downgrades to `d64a001`; audit
events and their original fields remain, while chain columns and checkpoints are
removed. Downgrade discards integrity evidence. Re-upgrading creates a new
baseline and must not be used to hide a failed verification.

## Evidence

`tests/integration/test_audit_chain.py` covers intact/edited chains, nested JSON,
middle/latest/all-row deletion, modified links and checkpoints, tenant isolation,
rollback, migration up/down/backfill, CLI exit codes/filtering, and eight parallel
PostgreSQL writers (32 events, contiguous sequences and no forks).
Set `DUTH70_TEST_POSTGRES_URL` to a disposable PostgreSQL database to run those
cases; tests create and remove their own unique schemas. CI's existing
`DUTH59_TEST_POSTGRES_URL` is also supported without changing the pipeline.
