# Hiring E2E tests

`web/e2e/hiring.spec.ts` runs Chromium against the production Compose web app,
Keycloak, API, PostgreSQL, RabbitMQ, outbox relay and notification worker.
`web/e2e/onboarding.spec.ts` also needs the onboarding worker, HRIS stub and the
`employees` realm. Actor setup submits Keycloak's login form over HTTP through
the real authorization-code/PKCE flow, follows the BFF callback and verifies
the resulting identity through `/api/tf/v1/me`. Each actor gets a separate
browser context and session, including the second recruiter. Cookies come from
the real servers; no tokens, Redis records or API responses are fabricated.
`web/e2e/authentication.spec.ts` separately exercises the browser login form and
checks actor identity and cookie isolation. Workflow actions use browser forms.

From the repository root:

```sh
export COMPOSE_PROJECT_NAME=talentflow-e2e
export COMPOSE_FILE=docker-compose.yml:docker-compose.e2e.yml
docker compose up --detach --build --wait api web outbox-relay notification-worker webhook-worker webhook-demo onboarding-worker
make seed
cd web
npm ci
npx playwright install --with-deps chromium
npm run test:e2e
```

Run this against an isolated local demo stack. The tests create synthetic
requisitions/candidates with unique names and leave their records for inspection.
They never purge Mailpit. To remove a disposable stack, run
`docker compose --profile workers down --volumes` from the root with the same
project name and ports. The workers profile also includes the optional retention
service if it was started.

For shared runners, export `COMPOSE_PROJECT_NAME` and all nine host-port variables
before starting Compose: `POSTGRES_PORT`, `MAILPIT_PORT`, `KEYCLOAK_PORT`,
`SEAWEEDFS_PORT`, `OTEL_GRPC_PORT`, `OTEL_METRICS_PORT`, `GRAFANA_PORT`, `API_PORT`,
and `WEB_PORT`. The same `WEB_PORT` and `MAILPIT_PORT` values configure
Playwright. `E2E_BASE_URL` and `E2E_MAILPIT_URL` can override those two derived URLs.
`DEMO_USER_PASSWORD` must match the value used by the seed command if overridden.
All accounts are the local demo identities documented in the quick start.

The two acceptance scenarios are:

- **DUTH-57 AC1:** recruiter opens a requisition and creates a candidate, moves to
  Screening, schedules an interview; interviewer submits feedback and sees it
  locked after reload; recruiter moves to Interviewing and creates an offer;
  manager approves step 1, admin approves step 2; recruiter moves to Hired and
  reloads. The test checks that hiring is unavailable between approvals, both
  approval decisions persist, new approval emails reach both actors through the
  worker, their bodies say approved, and the subject appears in Mailpit's UI.
  The current adapter emails the approval actor, rather than the candidate, and
  has a generic subject/body. New message IDs and recipients distinguish these
  deliveries from mail already in the inbox; isolate the stack from other writers.
- **DUTH-57 AC3:** two independent recruiter sessions read the same candidate.
  One commits Screening; the other tries Rejected with the original version.
  The actual API returns 409 Problem Details, the conflict prompt appears, and
  Refresh board shows Screening. A subsequent move uses the refreshed version.

`web/e2e/webhooks.spec.ts` covers the webhook admin screens (DUTH-141):

- The tenant admin registers `http://webhook-demo:8080/events?run=<uuid>` for
  `candidate_case.created.v1` and sees the signing secret once. The create
  response must keep `no-store` in `Cache-Control` through the BFF. The admin then
  creates a candidate. The delivery log shows the `webhook-worker` delivery as
  Succeeded with HTTP 204, polled through Refresh for at most 60s. Redeliver shows
  "Redelivery succeeded (HTTP 204)", and the log then holds the redelivery row.
  The test deletes its endpoint so reruns stay under the 10-endpoint tenant limit.
- A recruiter sees no Webhooks link and gets the forbidden page at
  `/settings/webhooks`; the API returns 403 for `GET /v1/webhook-endpoints`.

`web/e2e/onboarding.spec.ts` covers the DUTH-64 web acceptance criteria (DUTH-153).
The browser flow up to an approved offer is already covered above, so these tests
set it up through the real API. Hiring and everything after it use the browser.

- **Happy path (AC1, AC2):** the recruiter picks Hired, enters a start date of
  today +366 days and sees the API's `422` on the date field. The recruiter then
  hires with today +30 days. Within 30 s of the hire the candidate page shows the
  saga `Completed`, with all four steps succeeded and four tasks due on the start
  date. A recruiter sees no retry or cancel controls.
- **Compensation (AC3, AC10):** the test uses the documented setup in
  [onboarding.md](onboarding.md) unchanged. It recreates `onboarding-worker` with
  `ONBOARDING_FAULT_INJECTION=provision_account` and hires two candidates. The
  admin cancels the first saga while provisioning waits to retry. The saga ends
  `cancelled` and the employee record is undone. The second saga keeps the real
  10/30/120/300 s backoffs and ends `compensated` (the scenario allows 12 minutes).
  The recruiter sees no controls. The test then clears the setting and recreates
  the worker. The admin retries, and attempt 2 completes. Both actions send
  `If-Match` and an `Idempotency-Key`. A `finally` block restores the worker
  without the fault even when the test fails.

The compensation scenario runs `docker compose` from `web/`'s parent, so export
the same `COMPOSE_PROJECT_NAME` and `COMPOSE_FILE` as the stack. It runs
`docker compose up --detach --no-deps --force-recreate --wait onboarding-worker`,
so only the worker is recreated; without `--no-deps`, `flagd` would restart and
turn the onboarding gate off mid-test. Before hiring, both scenarios poll
`/v1/me` until `features.onboarding` is true, and each candidate page waits for
the panel to finish loading and show its steps. Stale-version (`412`) and wrong-state (`409`) feedback
is covered by `onboarding-panel.test.tsx`, because forcing those races between two
real admins would make the browser suite timing-dependent.

**AC2:** the `hiring-e2e` job in `.github/workflows/ci.yml` runs on every PR and
push to `main`, with non-default host ports. Its explicit service list starts both
the outbox relay and notification worker; both also run in the default stack
without a profile. No retries are used;
web assertions wait for observable state and email polling is bounded at 30s.

Playwright records all actor contexts. On failure, it retains a combined trace
and page screenshots under `web/test-results/`; it also writes an HTML report.
CI uploads these plus Compose status/logs for seven days. Locally open a report
with `npx playwright show-report`, or a trace with
`npx playwright show-trace test-results/<test>/trace.zip`.
Artifacts contain local demo login/session data; use only synthetic local data.

The suite uses one worker to keep the workflow ordered and isolate Mailpit
observations. It starts neither a development server nor its own infrastructure;
Compose readiness and seed must finish before running it.

## Hiring timeout regression (DUTH-221)

The hiring scenario keeps its 120-second timeout and zero retries. Its actor
sessions use HTTP rather than rendering Keycloak and clicking through login for
every role. A worker fixture authenticates the five actor
identities once and keeps their real `storageState` in memory. Each test restores
the matching state into a fresh browser context; roles never share sessions.
Authentication has its own 60-second worker-fixture budget; the test still has
120 seconds. An idle actor can lose its session after Keycloak's default
30-minute SSO idle limit, so suites longer than that must renew idle actors.
The recruiter navigates when creating the candidate;
the manager and admin open their offer directly, avoiding unused interview-page
renders. No session files are written. The BFF refreshes tokens normally during
the long-running onboarding scenarios.
The recruiter keeps the pipeline mounted while a second tab handles interviews
and offers, and uses the board's Refresh control after external approvals.
The interviewer persistence check overlaps independent recruiter work; independent
approval assertions and email checks also overlap. Every branch is awaited even
on failure, and negative permission checks still follow committed-state checks.
The interviewer reload and final recruiter reload still verify persisted state.
The Mailpit page is created only after delivery is confirmed and closed in the
test's `finally` block, rather than holding an unused default page throughout
the hiring workflow. A `Hiring checkpoint` line reports elapsed time from the
start of the scenario through the persisted Hired assertion, before email checks.
Worker authentication precedes this measurement; the Playwright summary includes
the overall run time. An `Actor authentication` line reports that setup separately.
Host load averages (1/5/15 minutes) are printed at scenario start and at Hired.

From `web/`, against a freshly seeded disposable stack, run:

```sh
npm run test:e2e -- hiring.spec.ts --grep "recruiter hires" --repeat-each=5 --retries=0
npm run test:e2e
```

Keep every approval, permission, feedback, persisted-stage and Mailpit assertion
when changing setup. The repeat command measures the original hiring path;
the full suite also checks the dedicated browser login and session isolation.

The test-only Compose override gives the API a 1,000-request/minute budget while
keeping rate limiting enabled. All actors share the BFF container's source IP;
the board fetches each stage separately, so the two scenarios can exceed the
normal 120-request budget on fast CI runners. The default Compose runtime keeps
its normal limit. Rate-limiter semantics remain covered by the backend suite.
