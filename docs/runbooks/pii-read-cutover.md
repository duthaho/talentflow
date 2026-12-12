# Candidate ciphertext read cutover (DUTH-214)

This release reads candidate names, email, consent and candidate idempotency
responses exclusively from their envelope ciphertext. It retains dual writes for
DUTH-216 and leaves plaintext columns present until DUTH-217.

Before deploying, run the DUTH-213 backfill and `pii_backfill --verify` as described
in [the backfill runbook](pii-backfill.md). Zero incomplete live cases is required:
a live row without a DEK or required ciphertext fails with a generic 500 rather
than falling back to its plaintext columns. Apply Alembic revision `d214a001` with
the migrator role; it removes the old plaintext email unique constraint. The
existing `(tenant_id, email_bidx)` constraint is the uniqueness authority.

The API and notification/onboarding workers need their existing service-specific
OpenBao AppRole credentials. There are no new environment variables, dependencies
or policies. The retention worker continues without OpenBao credentials.

## API changes

`candidate:pii:read` belongs to `tenant_admin` and `recruiter`. The shared presenter
keeps the full name and masks email as `x***@domain` for other callers. Existing
route authorization is unchanged, including auditors' existing candidate list and
detail access and interviewers' denial on the candidate list. Candidate responses
are never shared-cacheable; detail retains its private/no-store policy.

`GET /v1/candidate-cases?q=` now matches exact normalized email or all whole name
words (order independent). Prefix and substring matching are removed. Name words
use the frozen NFKC/casefold tokenizer, retaining accents. Email queries require
`candidate:pii:read` and return 403 without it; they never fall back to name
matching. Empty tokens, controls and lengths outside 2–100 return a static 422.
The picker and generated OpenAPI/client describe this breaking search change.

Candidate command replays decrypt the stored response and apply the current
caller's permissions. Route authorization still runs before replay. A purged
result returns 404 Problem Details `idempotency-result-purged`, including a retry
with a different payload under the tombstoned key; it never reruns the command.
TTL cleanup still deletes expired tombstones.

## Purge and outage behavior

Purge holds the candidate row lock and atomically deletes its DEK, clears both
blind indexes, NULLs candidate/consent ciphertext and plaintext, and tombstones
idempotency body/headers/fingerprint. It evicts the current UoW key and records
`pii.candidate.crypto_shredded` with identifiers only. It calls no key service.
The API synthesizes the existing redacted placeholder for anonymized rows.
A fresh live lookup cannot decrypt a purged case. Search excludes it, and staff
or careers reapplication can create a new case/DEK with the same email.

The guarantee concerns the live database. A saved pre-purge wrapped DEK and the
tenant KEK can still decrypt an old copy; candidate purge becomes final after DB
backup/WAL retention expires. Rotation/rewrap/minimum-version/trim operations and
tenant-key destruction belong to DUTH-215. This release does not claim retroactive
destruction of backups or already retained plaintext keys.

OpenBao network, sealed, denied and timeout failures return 503
`key-service-unavailable` with `Retry-After: 5`; they never return masked success
or plaintext fallback. Readiness stays 200/degraded if only OpenBao is down, so
non-PII reads remain available. Notification delivery defers its processing lease
without consuming its attempt budget; the lease expires before another attempt.
Onboarding rolls back a failed claim/local step so no external effect is falsely
completed. Names-only notification/interview readers decrypt only the two names.
The DEK cache lives in `session.info` and is cleared/overwritten on root commit,
rollback and close; list pages batch unwrap missing keys once per tenant/UoW.
CPython memory zeroing remains best effort.

## Verification and rollback

Run `bash scripts/verify_pii_openbao.sh` for disposable PostgreSQL/OpenBao
acceptance, and the hiring Playwright suite with the normal Compose stack
(including real OpenBao and workers). The normal Python suite, architecture tests,
web checks and builds remain required. New real-service tests cover the 100-case
batch, PostgreSQL contains-all query, stopped-service recovery, concurrent
uniqueness and purge rollback/live-key/backup boundaries.

Before the contract release, rollback means redeploying the prior plaintext-reader
application and downgrading `d214a001` to `d68a001`. This restores the plaintext
unique constraint. Purged plaintext stays NULL (it must not be reconstructed);
use a prior compatible reader or backport the redacted mapper for those rows.
Downgrade refuses rather than discarding data if legacy plaintext uniqueness is
violated. Later contract rollback/backup restoration is outside this release.
