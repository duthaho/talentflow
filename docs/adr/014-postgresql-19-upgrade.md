# ADR-014: PostgreSQL 19 — wait for 19.1, then upgrade in stages

Status: Proposed (DUTH-143 spike; no runtime or infrastructure change).
Date: 2026-12-05.
Issue: DUTH-143.

## Context

PostgreSQL 19.0 was released on 2026-11-19
([release notes](https://www.postgresql.org/docs/release/19.0/), E.1.1).
TalentFlow runs `postgres:17.12-alpine` in `docker-compose.yml` and in both
PostgreSQL service containers in `.github/workflows/ci.yml`. The OpenTofu
foundation (`infra/opentofu`) does not provision RDS yet, so there is no
production database to upgrade.

This ADR decides whether and when to move to PG19. It is based on the official
release notes and the repository at commit `52e6e5d`. It does not rely on the
DUTH-120 weekly digest. Claims from the issue that the release notes do not
support are listed under "Corrections to the issue".

### Evidence gathered in the spike

Throwaway check: `postgres:19-alpine` (19.0, digest
`sha256:cac45fb4…6e06f`) started on a loopback port, with no repository file
changed.

- `alembic upgrade head` ran every migration to `d70a002 (head)` with no errors.
- `python -m pytest` against that database: 840 passed, 38 skipped, coverage
  88.91% (gate 85%). The skips are environment-gated tests that need RabbitMQ,
  SeaweedFS, the onboarding services or extra disposable databases. Those
  paths are not covered by this evidence.
- Server defaults seen: `password_encryption = scram-sha-256`, `pg_hba` uses
  `scram-sha-256` for host connections, the role password is stored as SCRAM,
  `jit = off`, `default_toast_compression = lz4`,
  `max_locks_per_transaction = 128`, `data_checksums = on`.
- The image sets `PGDATA=/var/lib/postgresql/19/docker` and declares the volume
  `/var/lib/postgresql`. This is the only finding that requires a repository
  change before an upgrade (see below).
- `INSERT … ON CONFLICT (k) DO SELECT RETURNING`, `REPACK` and
  `REPACK (CONCURRENTLY) outbox_events`, `pg_stat_autovacuum_scores`,
  `pg_stat_lock` and `\h WAIT` all worked on an empty database. This shows the
  syntax exists. It says nothing about behaviour under load.

## Breaking changes checked against the repository

Every item in "E.1.2. Migration to Version 19" was reviewed. The table lists the
ones the issue named and the ones that could plausibly touch this repository.
The rest (system columns in `COPY FROM … WHERE`, CR/LF in object names,
`postgres_fdw` read-only propagation, subscription stats and wait-event
renames, index AM and planner hook API changes, `MULE_INTERNAL`,
`\crosstabview`) were checked and do not apply. There is no `COPY`, FDW,
logical subscription, extension or Postgres exporter in the repository.

| PG19 change (release-note section) | Applies? | Evidence in the repo |
| --- | --- | --- |
| Warning after successful MD5 authentication, `md5_password_warnings` (E.1.2) | No | No `pg_hba`, `POSTGRES_HOST_AUTH_METHOD` or `password_encryption` override in compose or CI. The official image defaults to SCRAM, confirmed in the spike. Keycloak runs `start-dev` without `KC_DB`, so it uses its embedded dev-file store and never connects to PostgreSQL. |
| RADIUS support removed (E.1.2) | No | Not used. |
| JIT disabled by default (E.1.2) | No (neutral) | No `jit` setting anywhere. The workload is short OLTP queries, where JIT rarely pays off. |
| `io_workers` removed, replaced by `io_min_workers`, `io_max_workers`, `io_worker_idle_timeout`, `io_worker_launch_interval` (E.1.2, E.1.3.1.2) | No | No server configuration file or `command:` override. There is no RDS parameter group in OpenTofu. Any future parameter group must use the new names. |
| Default TOAST compression `pglz` → `lz4` (E.1.3.1.2, not a migration item) | No | Affects only newly written values. It is storage-only: the audit chain (ADR-013) hashes logical values, so its hashes do not change. The official image is built with lz4. |
| `max_locks_per_transaction` default 64 → 128 (E.1.2) | No | Not set anywhere. |
| `standard_conforming_strings` forced `on`; pre-19 dumps made with it `off` will not load (E.1.2) | No (runbook note) | The setting is never turned off. `docs/runbooks/backup-restore.md` says to use `pg_dump` 17 from the host. After an upgrade it must say "a `pg_dump` at least as new as the server". |
| `json_array()` with no rows returns `[]` instead of `NULL` (E.1.2) | No | Not used in the app or migrations. |
| btree_gist `inet`/`cidr` opclass change; pg_upgrade refuses such indexes (E.1.2) | No | No `inet`/`cidr` columns or btree_gist extension. Trusted proxy CIDRs are parsed in Python. |
| FTS / pg_trgm / fuzzystrmatch reindex advice (E.1.2) | No | None of them is used. |
| Parallel vacuum workers share the cost delay limit (E.1.2) | No | No manual parallel `VACUUM`. |

### Changes from the Docker image and from PG18

These changes are not PG19 release-note items, but a 17 → 19 jump inherits them:

- **Data directory layout.** The official image for 18+ stores data under
  `/var/lib/postgresql/<major>/docker`. Compose mounts the named volume at
  `/var/lib/postgresql/data`. If only the image tag changed, PG19 would write
  to an anonymous volume and local data would silently not persist across
  `docker compose down`. The mount must move to `/var/lib/postgresql`.
- **No in-place local upgrade.** An existing `postgres_data` volume holds a
  PG17 cluster that a PG19 server cannot open. Local developers dump and
  restore with the existing runbook, or recreate the volume and re-seed
  (`make seed`).
- **Data checksums are on by default** at `initdb` (seen in the spike). This
  does not matter for dump/restore. For a future `pg_upgrade` from a cluster
  without checksums, the target must be initialized with
  `--no-data-checksums`.

### Drivers and tools

`psycopg[binary]` 3.3.5 (bundled libpq), SQLAlchemy 2.0.52 and Alembic 1.20.0
from `uv.lock` connected and migrated against 19.0 in the spike. The release
notes state no new minimum libpq or client version (E.1.3.6).

## Features that fit existing patterns

| Feature (section) | Fit | Verdict |
| --- | --- | --- |
| `REPACK`, with `CONCURRENTLY` rebuilding without an access-exclusive lock (E.1.3.3) | `outbox_events`, `webhook_deliveries`, `webhook_delivery_attempts` and `notification_deliveries` churn through updates and deletes. `REPACK (CONCURRENTLY)` replaces `VACUUM FULL`/pg_repack for reclaiming their space online. It uses a replication slot (`max_repack_replication_slots`, default 5). | **Adopt as an operations runbook** after the upgrade. No code change. |
| `INSERT … ON CONFLICT DO SELECT … RETURNING`, optionally `FOR UPDATE/SHARE` (E.1.3.2) | `app/api/idempotency.py` does `ON CONFLICT DO NOTHING RETURNING id` and then a second `SELECT`. `DO SELECT` returns the existing row in one statement and closes the window where expiry cleanup deletes the row in between (the `record is None → 409` branch). | **Adopt after PG17 is dropped from CI.** The same path also runs on SQLite in tests and has no SQLite equivalent, so it needs a dialect branch like the existing `pg_insert`/`sqlite_insert` split. Not worth doing while PG17 support remains. |
| `WAIT FOR LSN '…' [WITH (MODE …, TIMEOUT …)]` (E.1.3.1.6; syntax from `\h WAIT`) | Gives read-your-writes on a replica: the primary returns its commit LSN and the replica session waits for it before reading. | **Defer.** There is no read replica, and none is planned on the roadmap. Record it as the intended pattern if one is added. |
| `pg_stat_autovacuum_scores`, `pg_stat_lock` / `pg_stat_get_lock()` (E.1.3.1.3) | Would show autovacuum pressure on the outbox and delivery tables and per-lock-type contention (advisory locks in the audit chain, `lock_timeout` in idempotency). | **Adopt** as Grafana panels once a Postgres metrics source exists. There is none today: `observability/` has no postgres exporter. |

## DUTH-67 (Row-Level Security) interaction

The PG19 release notes contain no change to row-level security,
`CREATE POLICY`, `BYPASSRLS`, `security_barrier`, leakproof functions or
`current_setting()`/`set_config()`. The only nearby security item gives
`pg_read_all_data`/`pg_write_all_data` access to large objects (E.1.3.1.5).
TalentFlow does not use large objects or those roles. **PG19 does not change
the DUTH-67 design**: per-transaction `SET LOCAL`/`set_config` tenant context,
policies, and explicit bypass roles work the same on 17 and 19.

One note for later, not a design change: when the `REPACK` runbook
(follow-up 4) picks the role that runs it, check that role's privileges
against the bypass roles DUTH-67 defines. Since nothing changes the design,
nothing needs to be raised on DUTH-67 now.

## Corrections to the issue

- "md5 … will remove it later": the release notes add a warning and repeat
  that MD5 was deprecated in PG18. They do not announce a removal. Dropped.
- "`io_workers` replaced by `io_min_workers`/`io_max_workers`": it is replaced
  by four variables; the other two are `io_worker_idle_timeout` and
  `io_worker_launch_interval`.
- "Default TOAST compression is lz4": correct, but it is listed under General
  Performance, not under Migration.
- "`WAIT FOR LSN`": the release notes call it the `WAIT` command. The
  `WAIT FOR LSN` syntax comes from the PG19 reference page (`\h WAIT`).
- AWS: the RDS release-notes page lists PostgreSQL 19 only in the RDS
  Database Preview Environment (19.0, RC1, betas). The newest GA major on RDS
  is 18 (18.7), as of 2026-12-05.

## Options

1. **Upgrade now** (compose and CI to 19.0). The breaking-change cost is low,
   but nothing needs a PG19 feature yet. 19.0 is a .0 release two weeks old,
   and the production target (RDS) does not offer it. Local would run a major
   version production cannot run, which defeats the "same engine locally"
   rationale of ADR-003. Rejected.
2. **Wait for 19.x, then upgrade in stages.** Wait for 19.1 (next scheduled
   minor release: 2027-02-11, [roadmap](https://www.postgresql.org/developer/roadmap/))
   and test 17 and 19 side by side in CI. Move local to 19 when RDS offers
   19 GA, or when RDS is provisioned, whichever is later. **Chosen.**
3. **Do not upgrade / stay on 17.** PG17 is supported until November 2029,
   but that gives up `REPACK (CONCURRENTLY)` and `ON CONFLICT DO SELECT`,
   which fit the outbox and idempotency patterns. Rejected.
4. **Go to 18 instead.** 18 is GA on RDS today, but none of the features above
   is in 18. It would mean two data-directory migrations (17 → 18 → 19)
   within a year. Rejected unless RDS is provisioned before 19 reaches GA on
   RDS; then provision RDS on 18 and keep this plan for 18 → 19.

## Decision

**Wait for 19.x.** Do not change any runtime, compose, CI or infrastructure
configuration in DUTH-143.

Start the upgrade when **both** hold:

- PostgreSQL 19.1 or later is released and the Docker official image is
  published for it.
- Amazon RDS for PostgreSQL lists 19 as GA, not preview. If RDS is still not
  provisioned at that point, this condition is satisfied by default.

Until then, PG17 stays the single supported version. New code must not use
PG19-only syntax.

## Migration plan (when the triggers hold)

Expand/contract applied to the database engine: first support both versions,
then move the default, then drop the old one.

1. **Expand — CI matrix.** Run the `python` job (Alembic upgrade, `alembic
   current`, pytest) against `postgres:17.x-alpine` and `postgres:19.x-alpine`.
   Keep the compose smoke and e2e jobs on 17. Both must stay green. App code
   stays version-neutral.
2. **Switch the local default.** Compose moves to `postgres:19.x-alpine`, and
   the volume mount moves to `/var/lib/postgresql`. The backup/restore runbook
   gains a "17 → 19 local upgrade" section: dump with the 17 container,
   recreate the volume, restore into 19, or re-seed. It also says to use a
   `pg_dump` at least as new as the server. The compose smoke and e2e jobs
   move to 19. The CI matrix keeps 17 for one release cycle.
3. **Contract.** Drop 17 from the CI matrix. Only after that may PG19-only
   SQL (`ON CONFLICT DO SELECT`, `REPACK`) ship.
4. **Production (separate, when RDS exists).** Choose the RDS engine version
   at provisioning, with a parameter group that uses the PG19 `io_*` names. Do
   not set `md5` or `password_encryption`. RDS major upgrades are covered by
   the RDS issue, not here.

Rollback: step 1 has nothing to roll back. For step 2, revert the compose
change and restore the PG17 dump taken before the switch. Step 3 is reversed
by restoring the matrix entry, as long as no PG19-only SQL has merged yet.

## Follow-up issues (listed, not created)

Sliced by behaviour, in order. Each one merges and verifies on its own.

1. **CI proves the app on PostgreSQL 17 and 19.** Matrix the `python` job
   (step 1). Owner: Đà-DevOps. AC: both legs green, failure on either blocks
   merge.
2. **Local stack runs PostgreSQL 19 and keeps data across restarts.** Image
   bump, volume mount fix, runbook upgrade section, compose and e2e jobs on 19
   (step 2). Owner: Đà-DevOps. Review: Diễm-QA (local workflow change). AC:
   `docker compose down && up` keeps seeded data; documented 17 → 19
   dump/restore verified once.
3. **Idempotent POST replay survives concurrent expiry.** Use
   `ON CONFLICT DO SELECT` on PostgreSQL, keep the current path on SQLite, and
   add a test for the expiry race (step 3). Owner: Quốc-BE. Review: Đông-SA
   (ADR-005 amendment).
4. **Operators can reclaim outbox/delivery table bloat online.** Runbook for
   `REPACK (CONCURRENTLY)` on the outbox and delivery tables: when to run it,
   slot usage, verification. Owner: Đà-DevOps.
5. **Dashboard shows autovacuum and lock pressure.** Postgres metrics source
   plus Grafana panels from `pg_stat_autovacuum_scores` and `pg_stat_lock`.
   Owner: Đà-DevOps. Depends on a Postgres metrics exporter decision, which
   needs human approval if it adds a new service.

`WAIT FOR LSN` gets no issue until a read replica is planned.

## Consequences

- No change now. CI cost of the matrix is one extra `python` job (~the current
  job duration) during steps 1–2.
- The local volume move is a one-time disruption for developers. It is
  documented, and it is reversible by dump/restore.
- `ON CONFLICT DO SELECT` adds a dialect branch in idempotency. That cost is
  accepted because it removes a race, not for brevity.

## Revisit when

- PostgreSQL 19.1 ships (expected 2027-02-11) or RDS announces PG19 GA. Check
  the triggers.
- RDS gets provisioned before PG19 is GA on RDS. Re-evaluate option 4.
- A read replica is planned. Adopt `WAIT FOR LSN` for read-your-writes.
- A PG19 minor release notes a regression in `REPACK` or `ON CONFLICT`.
