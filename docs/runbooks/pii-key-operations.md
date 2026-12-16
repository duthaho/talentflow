# PII key rotation and crypto-shredding (DUTH-215)

Read [ADR 015](../adr/015-pii-envelope-encryption.md) and the
[expand/backfill runbook](pii-backfill.md) first. These commands change OpenBao
key material. Test destruction only in a disposable OpenBao; never target the
shared Compose instance's real tenants.

## Credentials and preparation

Use `KEY_SERVICE_BACKEND=openbao`, `OPENBAO_ADDR`, `OPENBAO_TRANSIT_MOUNT`,
`OPENBAO_TIMEOUT_SECONDS`, and the pinned `PII_BLIND_INDEX_KEY_VERSION`.
Operator commands require `--operator <operator-id>` for audit attribution.
Use the identifier from the authorized operational change record.
Operator commands use `DATABASE_URL` with the restricted app database role and
bind the UUID to the transaction's RLS context. Rewrap uses
`WORKER_DATABASE_URL` with the registered `pii-rewrap` worker identity.

An authorized OpenBao administrator issues an on-demand SecretID for the
`tf-key-rotate` or `tf-tenant-purge` AppRole. Supply `OPENBAO_ROLE_ID` and
`OPENBAO_SECRET_ID` (or their `_FILE` variants) only to the one-shot command.
For example, in an administrator's authenticated Bao shell:

```sh
bao read -field=role_id auth/approle/role/tf-key-rotate/role-id
bao write -field=secret_id -f auth/approle/role/tf-key-rotate/secret-id
```

Capture outputs in protected secret storage; do not paste them into tickets,
logs or shell arguments. Substitute `tf-tenant-purge` for destruction. The
command exchanges these credentials once, requires exactly the intended policy
and a token lease of at most 900 seconds, then discards the AppRole credentials.
It never renews or re-authenticates. API, worker, root, provisioning and longer
leases are rejected. Never mount operator credentials into a running service.
Rewrap instead uses the existing `tf-rewrap` AppRole, which can rewrap without
reading plaintext DEKs or key configuration. Provisioning remains a separate
explicit `pii_keys provision` operation; never provision an existing shredded
tenant as a recovery attempt.

## Rotate without downtime

Finish backfill verification before rotation. Set `PII_REWRAP_GRACE_SECONDS`
to at least the maximum lifetime of an in-flight PII-writing transaction (default
60 seconds); enforce that bound operationally and drain any older transactions
before finalization. Use the same setting on every operator invocation. Never
lower it to bypass the wait in a real deployment.

```sh
python -m app.workers.pii_keys rotate --tenant <tenant-uuid> --operator <operator-id>
# With tf-rewrap credentials, substitute the version printed above:
python -m app.workers.pii_rewrap --tenant <tenant-uuid> --version <version> --batch-size 100
python -m app.workers.pii_rewrap --tenant <tenant-uuid> --version <version> --verify
# After the grace period, with fresh tf-key-rotate operator credentials:
python -m app.workers.pii_keys finalize-rotation --tenant <tenant-uuid> --operator <operator-id>
```

`rotate` appends `pii.kek.rotated` to the durable audit chain, recording version
and time. New DEKs use the newest KEK immediately. Readers continue to unwrap
both old and new wraps. Rewrap changes only `wrapped_dek` and its parsed
`kek_version`; candidate ciphertext, consent, idempotency ciphertext and blind
indexes remain byte-for-byte unchanged. **Never rotate the HMAC key**: indexes
stay pinned to the original HMAC version for uniqueness and search.

Each batch locks live candidate rows with `FOR UPDATE SKIP LOCKED` in purge's
case-before-key order, calls transit once and updates wraps with a compare-and-set
predicate on tenant, case and old wrap. No insert/upsert occurs. A concurrent
purge either waits then deletes the wrap, or holds the lock and is skipped.
Interrupted batches roll back; committed batches survive. Rerun the same command
to resume. A locked final row is not completion: verification counts all old
wraps, including skipped rows, and exits 1 while any remain. A completed pass
appends `pii.dek.rewrap_completed` with version and count only.

Finalize checks the latest rotation checkpoint, grace period, every stored old
wrap and every live candidate missing its DEK. Incomplete work is refused; rerun
rewrap after competing transactions finish. Only then does it raise
`min_decryption_version` and append `pii.kek.min_decryption_raised`. Saved older
wraps are now refused; current wraps still decrypt. Operator actions serialize
on the tenant row. Avoid overlapping rotations; if one occurs, finish rewrap
for the newer version and its grace window. If OpenBao rotates successfully but
the DB audit commit fails, finalize refuses the uncheckpointed version; a fresh
`rotate` creates a new checkpoint/version and safely restarts the sequence.

## Candidate purge

Use the existing retention policy and retention worker (`python -m
app.workers.retention`), honoring legal holds and due dates. It locks the case,
deletes `candidate_data_keys`, clears ciphertext and blind indexes and records
anonymization in one DB transaction without OpenBao credentials. DUTH-214 owns
full replay tombstones; DUTH-216 owns NULLing legacy plaintext, and DUTH-217
owns dropping those columns. At the expand-stage baseline, plaintext redacted
placeholders and legacy replay behavior remain. This stage alone does not
establish the final no-plaintext-at-rest guarantee.

## Tenant purge (irreversible)

Obtain authorization for the exact tenant UUID and record it in the operational
change record. Stop its new work first. Tenant-row deletion is a separate action;
this command does not delete DB rows or override a retention/legal-hold decision.
Use fresh `tf-tenant-purge` credentials:

```sh
python -m app.workers.pii_keys destroy-tenant --tenant <tenant-uuid> --operator <operator-id>
```

Type the exact canonical tenant UUID at the prompt; there is no confirmation
bypass flag. Before any deletion, the command commits
`pii.tenant.keys_destroyed` to the tamper-evident audit chain. This event records
the **destruction request**, not proof that the network operation finished.
The CLI reports success only after setting `deletion_allowed=true`, deleting
both `tf-kek-<uuid>` and `tf-hmac-<uuid>`, and verifying **both return 404**.
Neither plaintext keys nor wraps nor blind indexes enter the audit payload.

If a delete or verification fails, assume partial destruction, retain the audit
record and rerun with fresh credentials and confirmation. Already absent keys
are skipped and both absences are verified again. Subsequent rotate/finalize
commands refuse a tenant with a destruction-request audit event. Provisioning
enforces the same guard under the tenant operator lock: `provision --tenant <uuid>`
exits with an error for that tenant; `provision --all` skips it and reports
`Skipped destroyed tenants: <count>` while provisioning other tenants. This also
blocks provisioning after a partial or failed destruction request. Keep the
durable audit record intact. New material cannot decrypt saved ciphertext. Other
tenants' keys are untouched. Existing in-flight DEKs in process memory are not retroactively
revoked; finish or stop those units of work and discard their caches.

## OpenBao unavailable or access denied

Stop maintenance and investigate service health, unseal state, TLS/networking,
and the selected short-lived policy; never fall back to plaintext or a root
credential. Runtime PII requests fail closed with `503`, while readiness is
`200 degraded` so non-PII routes stay usable. Rewrap rolls back its failing batch;
restart with the same target version after recovery. A failed finalize never
permits skipping DB checks. If the minimum was raised before an audit-commit
failure, rerunning finalize reconciles the audit after those same checks. A
failed destroy follows the partial-destruction procedure above. Sanitized errors
must not be replaced with raw HTTP response/credential dumps.

## Backup windows and optional trim

Candidate purge removes only the live DB wrap. A saved wrap in DB backups or
WAL is decryptable until those copies expire. Record the actual DB backup and
WAL retention in the deployment change record; the showcase configures no
external archive and promises no numeric production window. To close the saved
wrap window, optionally rotate, rewrap surviving keys, finalize the minimum and
**trim** retired KEK versions. Trim is a separate, explicitly authorized operator
operation; the shipped rotation policy intentionally cannot perform it. It makes
old backups' PII unrestorable. Before trimming, inventory required backups and
obtain a documented decision to forfeit them; do not loosen the running policies.

Raising the minimum alone does not erase old KEK material. A tenant purge is
final against restored DB copies only while the destroyed OpenBao keys remain
absent; a pre-destroy OpenBao storage snapshot can restore them. Expire all such
snapshots/recovery copies before claiming finality. After DUTH-217's contract,
schedule `VACUUM FULL` on candidate and consent tables and expire pre-contract
DB backups/WAL containing plaintext. That blocking maintenance requires its own
approved window; do not run it from this CLI.

## Disposable acceptance

`OPENBAO_PORT=<free-port> POSTGRES_PORT=<free-port> bash
scripts/verify_pii_openbao.sh` starts a unique isolated stack, runs strict real
transit/Postgres acceptance and removes its containers and volumes. Tests cover
concurrent reads/writes during rewrap, interruption, SKIP LOCKED, both purge
orders, unchanged ciphertext/indexes, minimum-version rejection, captured wraps
after tenant destroy and another tenant's continued decrypt/search operation.
No schema migration or new dependency is introduced by DUTH-215.
