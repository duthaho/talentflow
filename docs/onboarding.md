# Onboarding operations

The API and worker implement stage 1 of [DUTH-64](specs/DUTH-64.md). Stage 2
(DUTH-153) adds the optional start date to the web hire dialog, the onboarding
panel on the candidate page and the browser E2E (`web/e2e/onboarding.spec.ts`).
The hire remains `hired` even if onboarding compensates.

## Web panel

The panel reads `GET /v1/candidate-cases/{id}/onboarding` and refreshes every
3 s while the saga is `running` or `compensating`, or while a hire in an enabled
tenant waits for its saga. That wait stops after 60 s, because a hire made
before the gate was on, or skipped during a flagd outage, never gets a saga; the
panel then says no onboarding was started and offers Refresh. It shows each step's status, attempts, `last_error`
class, next attempt and undo status, plus the tasks. It shows no personal data.
It is hidden only when `features.onboarding` is false and no saga exists.
Retry and cancel buttons render only from the response's `actions`; the web
does not decide who may act. Both send `If-Match` from the saga version and a
fresh `Idempotency-Key`. A `412` or `409` shows an explanation and reloads the saga.

## Run locally

Use `docker compose up -d --build onboarding-worker notification-worker outbox-relay`.
The dependencies include the internal HRIS stub and the imported `employees` realm.
The release flag `release.onboarding.saga` defaults off; the demo tenant is targeted on.
`GET /v1/me` exposes `features.onboarding`. Provisioning secrets belong only to the
onboarding worker; `HRIS_STUB_TOKEN` also belongs to the stub. Public development
credentials in Compose are examples, and production rejects them.

Configuration names: `KEYCLOAK_ADMIN_URL`, `KEYCLOAK_ONBOARDING_REALM`,
`KEYCLOAK_ONBOARDING_CLIENT_ID`, `KEYCLOAK_ONBOARDING_CLIENT_SECRET`,
`HRIS_STUB_URL`, `HRIS_STUB_TOKEN`, `ONBOARDING_FAULT_INJECTION`, and existing
`WORKER_*` settings. Production provisioning requires HTTPS and private secrets.
The API does not load worker provisioning credentials.

For a compensation demo, set `ONBOARDING_FAULT_INJECTION=provision_account` and
recreate only the worker with
`docker compose up -d --no-deps --force-recreate onboarding-worker`. Without
`--no-deps`, Compose also recreates `flagd`, and the gate is off until it is back.
Hire an approved candidate in an enabled tenant. The real retries remain
10/30/120/300 seconds; compensation starts after all five attempts fail.
The employee is removed, and the saga ends `compensated`. Clear the setting and
recreate the worker before an admin retry. The allowed names are `create_employee`,
`provision_account`, `schedule_tasks`, `notify`; unknown names fail startup.
Injection is accepted only in development/test. A notify failure ends
`completed_with_warnings`, retaining employee, account and tasks.

## API contract

The executable contract is `/openapi.json` (`app/api/onboarding_router.py`).
`PATCH /v1/candidate-cases/{id}/stage` accepts `start_date` only for `hired`,
from today through today +365 UTC inclusive. An omitted date resolves from the
hire event's UTC date +14, even when consumed later.

`GET /v1/candidate-cases/{id}/onboarding` returns the current attempt, steps,
tasks, warning and actor-specific `actions`, with `ETag`. It remains readable when
the gate turns off. Earlier attempts remain in PostgreSQL and action audit.
Retry/cancel return 202 and require `If-Match`; use an `Idempotency-Key` to replay
a successful command. Error order: 401, role 403, ownership 404, feature 403,
428/412, state 409. Retry is allowed only from `compensated`, before erasure,
up to five saga attempts. Cancel is allowed only before tasks commit (the pivot).
The response schema and fault setup are the stage-2 integration contract.

## Recovery R6: skipped hires during a flag outage

Recovery is limited to events younger than **30 days**, the inbox retention
window. Enabling the flag does not backfill inboxed hires. On an operator-owned
local/disposable stack, confirm the case is still hired, not anonymized, and has
neither a saga nor an erasure tombstone. Re-enable the tenant flag. Find the original
`candidate_case.stage_changed.v1` event and its original envelope/ids in the outbox.
In a controlled transaction remove only `inbox_messages` matching
`consumer='onboarding'` **and that exact event id**. Republish the original envelope
directly to `onboarding.events`, using the procedure in
[events/operations.md](events/operations.md). Do not republish to the exchange:
other consumers have already processed it. Verify a single saga starts; repeat
recovery cannot create a second saga because `(tenant_id,candidate_case_id)` is
unique. Never remove erasure tombstones or reset the whole inbox.
This procedure is not authorization for an agent to write a shared database.

## Compensation failure and erasure (S10)

`compensation_failed` stops automatic progression. Read `last_error` (a symbolic
class/code only), the failed step's `compensation_status`, and its `external_ref`
from the operator's database view. Confirm ownership by saga id before manual
cleanup: the HRIS key is the saga id; Keycloak username is `tf-<case-id>` and the
`onboarding_saga_id` attribute must match. Never delete a directory account with a
missing/different attribute. HTTP delete and missing-resource 404 are idempotent.
Record external cleanup in the incident/DSAR record; do not pretend manual cleanup
has restarted the stopped saga. Retry through the API is limited to `compensated`.

Candidate erasure before the pivot requests compensation. Every attempted HRIS
or directory step is cleaned up when it is abandoned, including a step in
`retry_wait` whose earlier attempt timed out after the remote effect. Exhausted
retries, a later 5xx, deadline expiry, admin cancellation and erasure all use this
same conservative rule: compensate the attempted step itself, then prior steps
in reverse order. Missing resources are successful no-ops, and directory deletion
still requires the saga ownership attribute. A live in-flight effect is fenced
until its result or lease expiry. Failed cleanup ends `compensation_failed`;
the saga never claims `compensated` or `cancelled` before cleanup succeeds.
Every subsequent candidate read is suppressed. After the pivot, notify is skipped; existing HRIS/directory records are
retained under decision R4. **Every erasure request for a hired person must be
forwarded to the HRIS and directory owner using the external reference ids**.
This is also the DUTH-69 DSAR handoff rule; deleting/anonymizing the recruiting case
does not erase downstream employment data. Erasing a `compensation_failed` saga
records the audit event and counter `onboarding_erasure_cleanup_required` (saga id
only in logs), requiring the same owner to remove any stranded PII.

## Observe and verify

### Broker trust and recipients (S6 / L1)

Broker credentials do not authorize a recipient. S6 revalidates the tenant's
case as hired and not erased. The hire actor is read from the latest matching
`candidate_case.stage_transitioned` audit record whose `to_stage` is `hired`,
scoped to that tenant and case; the event's `actorid` never selects a recipient.
If that audit record is absent, only the requisition creator is eligible.
The application recipient policy uses audit and authorization ports, backed by
SQL adapters, so this rule is shared by the consumer, notify and email sender.

Both recipients must remain tenant members. The hire actor must additionally
hold `candidate:transition` when notify runs and again when the pending email is
sent. The requisition creator remains independently eligible by membership,
including when they are also the hire actor. Recipients are deduplicated. If
notify finds none, the saga ends `completed_with_warnings` / `no_recipients`;
otherwise it completes normally. A later revocation suppresses pending mail
without changing an already completed saga. The sender resolves recipients from
trusted records again, protecting queued deliveries and pre-fix saga rows too.
This closes L1 without changing the event or database schema. Broker compromise
can still trigger processing of an existing hire; broker access controls and
the S6 case, erasure, flag and deduplication checks remain required.

The worker exposes `/health/live`, `/health/ready`, `/metrics` on internal port
8005. Metrics use bounded `status`, `step`, `outcome` labels:
`talentflow_onboarding_sagas_total`, `talentflow_onboarding_step_attempts_total`,
`talentflow_onboarding_running`; consumer outcomes include `skipped_flag_off`.
A messaging dashboard row shows outcomes and active sagas.

`scripts/verify_onboarding.sh` builds the changed images, starts an isolated stack,
verifies a healthy worker, runs migrations and all onboarding acceptance tests
against PostgreSQL, RabbitMQ, Keycloak, HRIS and Mailpit, and tears down only its
own containers/volumes. It uses a dedicated broker vhost and per-test DB schemas.
The crash tests kill a child after the remote effect and before outcome commit.
Do not count skipped service tests as acceptance evidence. Set
`ONBOARDING_VERIFY_FULL=1` to run the whole backend suite with those endpoints.
