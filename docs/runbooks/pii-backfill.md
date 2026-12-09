# Candidate PII expand and backfill (DUTH-213)

This is stage 68.2 of `docs/specs/DUTH-68.md`. Apply migration `d68a001`
with the migrator credential, then deploy the dual-writing application. No
plaintext columns or existing indexes are dropped. Staff/careers creation,
consent, and candidate-command idempotency bodies gain encrypted companions.
Reads, substring search, API responses and plaintext idempotency replay are
unchanged in this stage. Ciphertext reads and the search/index switch belong to
DUTH-214; removing plaintext belongs to DUTH-216/217.

`candidate_data_keys` uses a composite case/tenant FK, forced RLS and runtime
DML grants. New values use the ADR 015 AES-GCM codec and frozen tokenizer.
The KEK version comes from the returned wrap. `CandidatePiiVault`, exposed by
`candidates.pii`, checks the verified session tenant before any key operation;
maintenance jobs join keys on both case and tenant. DEKs are cached in the
session only and wiped on commit, rollback or close. Candidate commands with an
Idempotency-Key defer their commit until response-body encryption succeeds;
crypto failure rolls back the reservation, case, key, events and audit together.
The response finalizer rejects a nested candidate PII body without a subject.

## Run against a local deployment

Provision existing tenants first using the explicit provisioning command from
ADR 015. The demo seed provisions its fixed tenant and backfills any existing
demo candidates through the same vault; it does not create sample candidates.
The seed mounts only `tf-backfill` and `tf-key-provision` credentials.

Run the backfill from an application image/environment with these settings:

- `WORKER_DATABASE_URL`: the worker-role database connection.
- `KEY_SERVICE_BACKEND`: `openbao`.
- `OPENBAO_ADDR`, `OPENBAO_TRANSIT_MOUNT`, `OPENBAO_TIMEOUT_SECONDS`.
- `OPENBAO_ROLE_ID` / `OPENBAO_SECRET_ID` (or their `_FILE` variants): the
  `tf-backfill` AppRole, never the provisioning/operator credential.
- `PII_BLIND_INDEX_KEY_VERSION`: the pinned HMAC version used by the API.

```sh
python -m app.workers.pii_backfill --batch-size 100
python -m app.workers.pii_backfill --verify
# Optional tenant scope:
python -m app.workers.pii_backfill --tenant <tenant-uuid> --verify
```

The job locks only live, incomplete cases with `FOR UPDATE SKIP LOCKED` and
commits each batch. It fills candidate fields, consent and stored candidate
responses, including legacy responses whose subject is recoverable from their
body's case id. DEK creation uses `ON CONFLICT DO NOTHING` and loads the winning
wrap if one already exists. Re-running a completed job leaves complete cases
untouched. Interrupted/uncommitted batches roll back and can be resumed.
Legacy normalized-email collisions fail the unique blind index transaction;
resolve the source data explicitly rather than discarding a candidate/key.

`--verify` does not contact OpenBao. It prints the count of incomplete live
candidates and exits 1 unless that count is zero. It checks all required case
columns, key existence, non-NULL consent text and candidate idempotency bodies.
Anonymized rows are excluded. A worker can temporarily skip every remaining
locked case and finish its pass; rerun and verify once competing transactions
finish. Do not proceed to the read-switch stage until verification returns 0.
The previous application can still write plaintext after expand; after a
rollback, rerun the backfill before switching reads.

## Purge sequencing clarification

Phương-CTO confirmed on DUTH-213 that P10's phrase “plaintext NULL during
dual-write” does not apply to this stage. Purge locks the case before deleting
its DEK and clearing ciphertext, email index, name indexes and subject-linked
`body_enc`. It retains today's plaintext `Redacted` / `Candidate` / synthetic
purged email placeholders and the existing idempotency body/replay behavior.
Full idempotency tombstones and 404 replay belong to DUTH-214. NULLing plaintext
and removing placeholders belongs to DUTH-216. The retention worker needs no
OpenBao credential. Backfill cannot resurrect a purged case: either it holds
the lock first and purge subsequently deletes its work, or purge holds it first
and backfill skips/rejects that row.

## Validation and rollback

`bash scripts/verify_pii_openbao.sh` creates disposable Postgres/OpenBao services,
bootstraps real database roles and AppRole policies, migrates, runs the strict
`pii_openbao` suite, then tears down only its project and volumes. Override
`OPENBAO_PORT` and `POSTGRES_PORT` if the default local test ports are occupied.
The suite covers populated upgrade/downgrade, legacy inserts after expand,
resume/rerun, both purge/backfill orders and RLS-hidden foreign cases with no
key operation (checked against OpenBao audit output).

Before the later plaintext-removal stage, rollback is redeploying the previous
app. `alembic downgrade d211a002` removes only this stage's encrypted storage and
restores plaintext NOT NULL constraints, keeping legacy data and uniqueness.
It refuses if a later application has already NULLed those fields; it cannot
reconstruct discarded plaintext. Do not use this downgrade after DUTH-216.
