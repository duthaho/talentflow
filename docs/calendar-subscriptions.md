# Calendar capability lifecycle

`POST /v1/calendar-subscriptions` counts active links for the target interviewer
in the authenticated tenant, for both `calendar:self` and `calendar:manage` callers.
Active means `revoked_at IS NULL` and `expires_at > now`. At the configured cap,
creation returns **409 application/problem+json** with detail
`Active calendar subscription limit reached`; no subscription or audit is written.
Revoking or expiring a link releases capacity immediately. Lowering the cap leaves
existing links usable but prevents creation until the active count falls below it.

On PostgreSQL, creation locks the target membership row with `SELECT FOR UPDATE`
before counting, and holds that lock through insert, audit and commit. Concurrent
requests therefore share the same per-tenant/interviewer quota, including when
there are no existing links. PostgreSQL's default READ COMMITTED isolation gives
the waiting creator a fresh count after the first commits. SQLite is a lightweight
test backend; the concurrency proof uses real PostgreSQL app-role connections.

`GET /v1/calendar-feeds/{token}.ics` requires a current membership with role
`interviewer` in the subscription's tenant. Removing that membership or changing
the role returns **404** (`Calendar feed not found`), just like an unknown,
expired or revoked token. Membership in another tenant does not grant access.
Existing token lookup and RLS tenant binding stay in place; the subsequent feed
query checks membership before fetching any appointments.

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `CALENDAR_MAX_ACTIVE_LINKS_PER_INTERVIEWER` | `10` | Positive maximum active links per tenant/interviewer; API setting. |
| `CALENDAR_SUBSCRIPTION_RETENTION_DAYS` | `30` | Positive days to retain inactive links; retention worker setting. |

Supply these values to the API/worker environment; Compose forwards them through
its shared runtime environment. No new secret, dependency or migration is needed.

The scheduled retention worker removes links whose expiry **or** revocation is
strictly older than the retention cutoff (the earlier event makes the capability
inactive). Recent inactive links and active links are preserved. Cleanup runs even
for tenants without a candidate retention policy, in batches limited by
`RETENTION_WORKER_BATCH_SIZE`, under the worker's existing database-wide lock.
Each deletion appends `calendar_subscription.purged` with actor `system:retention`,
the subscription id as aggregate/correlation id, and empty metadata, in the same
transaction. Tokens, hashes and feed URLs are never included. Audit history is
retained after deletion; cleanup does not alter the hash-chain protocol.

Verification: `tests/integration/test_calendar_subscriptions.py` covers HTTP quota
and membership behavior; `test_calendar_retention.py` covers batching, scheduling,
preservation and audit rollback; `test_calendar_postgres.py` exercises concurrent
creation and membership/cleanup queries with migrated RLS schemas and real roles.
Rollback is a code/config revert; already purged inactive links cannot be restored.
