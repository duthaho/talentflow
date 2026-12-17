# Candidate PII contract (DUTH-217 / rollout 68.5)

Alembic `d68a002` completes AC9 of [DUTH-68](../specs/DUTH-68.md).
It drops `candidate_cases.first_name`, `last_name`, `email` and
`candidate_consents.text`. Runtime readers and writers already use ciphertext.
The non-PII `idempotency_records.body` column remains for other command results.
No API response or permission contract changes.

## Release gate

Deploy only after the ciphertext-only release (`57cf705`, PR #92) is stable.
Before approving the contract, verify CI on that main revision and the
`hiring-e2e` job on the contract PR. Run `bash scripts/verify_pii_openbao.sh`
against disposable services: it covers empty and populated upgrades, guards,
staff/careers writes, replay, worker readers and the catalog scan with negative
controls. Earlier rollout tests explicitly target their historical revisions;
they cannot downgrade through the contract.

Before applying M2, run the backfill's `--verify` against the pre-contract
schema with the worker role. Resolve incomplete live cases before proceeding;
never manufacture missing ciphertext from NULL legacy fields. Take a verified
pre-contract database backup and record the matching application revision and
OpenBao recovery state. Verify restoration in an isolated environment under the
existing backup procedures. This document does not authorize shared or production
database changes, backup deletion or key operations.

## Upgrade

With the migration role, run `uv run alembic upgrade d68a002` in the approved
deployment window. M2 needs no OpenBao connection. It takes transaction-scoped
exclusive locks on cases, keys, consents and replay records; allow for a write
pause and finish long-running transactions beforehand.

The guard counts live cases missing any required ciphertext, email/name index
or tenant-matching DEK, plus live consent rows without ciphertext. Purged shells
are excluded. It also refuses any remaining candidate replay body, including
legacy or nested PII bodies without `subject_id`, even if `body_enc` exists.
Remove those bodies through the approved cutover/backfill or retention process;
do not bypass the guard. Errors report counts only.

Guard and DDL share one transaction on PostgreSQL: a refusal leaves columns and
the recorded revision intact. The migration adds
`ck_candidate_cases_pii_present` as `NOT VALID`, then `VALIDATE`s it before commit.
The check requires all three case ciphertexts and both indexes on live rows;
purged rows may hold NULLs. The DEK relationship and consent/replay readiness are
verified by the migration guard, not by a cross-table CHECK constraint.

After upgrade, confirm revision `d68a002`, removed plaintext columns and the
validated constraint. Re-run the staff/careers, replay and worker smoke paths
and catalog scan. The legacy `pii_backfill` CLI deliberately exits 2 after M2,
before loading key credentials: those source columns no longer exist.

## Physical cleanup and backup expiry (P13)

Dropping columns does not erase old heap pages, WAL or backups. In a separately
approved maintenance window, using the migration/maintenance role and enough
temporary disk space, run each command **outside a transaction**:

```sql
VACUUM FULL candidate_cases;
VACUUM FULL candidate_consents;
```

Both commands rewrite their tables and hold an exclusive lock; schedule downtime
or a write pause. Run `ANALYZE candidate_cases;` and
`ANALYZE candidate_consents;` afterward. Verify live behavior and the scan again.
M2 intentionally does not execute this blocking maintenance itself.

Record the contract and rewrite times in the deployment record. Inventory and
expire all database backups, base backups and archived WAL taken before the
contract under the retention policy, including replicas and off-site copies.
Physical backups and WAL captured between the contract and the table rewrites
may also retain dropped values; include those copies in the expiry inventory.
Wait for the last retained plaintext-bearing copy to expire before asserting
physical plaintext removal. Do not delete recovery material ad hoc to shorten
this window. Candidate purge remains subject to DB backup/WAL retention; tenant
purge also depends on expiry of pre-destroy OpenBao snapshots. See the
[key operations runbook](pii-key-operations.md#backup-windows-and-optional-trim).

## Rollback: restore only

`alembic downgrade` across `d68a002` raises an explicit error without changing
the revision. Recreating empty plaintext columns would not restore their data
or the previous guarantees. There is no automatic down migration.

Stop writers and workers in the approved recovery window. Restore the verified
pre-contract database backup into an isolated recovery database, and recover
compatible OpenBao state if needed, following the key operations runbook. Check
the restored Alembic revision and deploy its matching pre-contract application.
Verify staff/careers, replay, worker reads and tenant isolation before routing
traffic to the restored database. Reconcile writes lost since the recovery point
and reapply any purge/legal-hold decisions made afterward; a restore must not
silently resurrect erased data. Keep the contracted database isolated until
recovery is accepted. Restoring pre-contract copies reintroduces their plaintext
and retention window; repeat the rollout and physical-cleanup steps when ready.
