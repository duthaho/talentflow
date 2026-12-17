# Stop plaintext writes (DUTH-216 / rollout 68.4)

This is the historical pre-contract procedure. After `d68a002`, follow the
[contract runbook](pii-contract.md); downgrading through M2 is refused.

This release removes `candidate_cases.first_name`, `last_name`, `email` and
`candidate_consents.text` from the runtime ORM. Writers pass plaintext directly
to the vault, which persists only ciphertext and blind indexes. Purge clears
ciphertext and renders redacted fields in memory; it writes no placeholders.
The API contract remains unchanged from the ciphertext read release.

Before upgrading, finish the backfill with the preceding release and run
`uv run python -m app.workers.pii_backfill --verify` (zero incomplete cases).
Stop all earlier writers, including API, careers and seed processes, and deploy
the new writers. Run `uv run alembic upgrade head` as the migrator.
Before clearing anything, `d216a001` refuses to run if a live case still has
plaintext without the corresponding ciphertext, including consent text joined
to its live case. The error reports only row counts for cases and consents,
never PII or row IDs. Finish the backfill, verify it again and retry the upgrade.
Already-purged cases (`anonymized_at IS NOT NULL`) do not block cleanup.
`d216a001` sets the four legacy fields and already-encrypted candidate
idempotency plaintext bodies to NULL; no columns, constraints,
keys, ciphertext or indexes are dropped or rewritten. The rollout-only legacy
mappings remain confined to the backfill tool, which reads old fields and
writes ciphertext. They are not the runtime persistence contract.

Rollback: redeploy release `1f32ac4` (68.3) against this same database. It reads
ciphertext even when every legacy field is NULL. No database downgrade is
required. Downgrading `d216a001` is intentionally a no-op: erased plaintext
cannot be reconstructed. The historical release resumes dual writes, so stop
its writers before returning to 68.4. With the 68.4 migration files, run
`uv run alembic downgrade d214a001` (the cleanup downgrade is a no-op), then
`uv run alembic upgrade head` to repeat the NULL updates. Do not
roll back to a plaintext-reading release. DUTH-217 owns column removal and its
separate guard; leave those columns present until E2E stability is accepted.

Verification: `bash scripts/verify_pii_openbao.sh` uses a disposable PostgreSQL
and real OpenBao stack. `test_pii_plaintext_cutover.py` scans every table and
column discovered in the application schema's PostgreSQL catalog, using the
migrator's BYPASSRLS connection. Native JSON, arrays and binary values are
searched recursively for synthetic sentinels. A newly created control table
proves detection in each representation. The test also archives `1f32ac4` and
executes that release in a separate interpreter against the upgraded database:
staff reads/create/search, encrypted replay, careers duplicate/new application,
and notification/onboarding worker readers must all work.

NULL updates do not erase old WAL, dead tuples or backups. The backup window
and later physical cleanup follow the existing PII runbooks; this migration
makes no claim to erase historical copies.
