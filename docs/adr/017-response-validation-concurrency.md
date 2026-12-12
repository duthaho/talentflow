# Response validation without a second worker (DUTH-243)

## Problem

Synchronous SQLAlchemy reads retain their connection until the request session
dependency exits. FastAPI runs a synchronous endpoint and then validates its
response in separate worker calls. With 40 worker tokens and 15 connections
(5 pooled plus 10 overflow), new requests can occupy all workers waiting for
connections while completed reads wait for a validation worker. Pool timeouts
eventually break the cycle with HTTP 500 responses.

Public application intake had an additional gap: tenant lookup opened a
transaction in one worker call and submission queued a second worker call.

## Decision

Use the shared API router and `ResponseRoute` for every API router, including
`CommandRoute`. Its asynchronous adapter runs the original synchronous endpoint
in the existing worker pool. FastAPI then validates and serializes the returned
DTO on the event loop, as it already does for asynchronous endpoints. There is
no additional worker acquisition between endpoint return and session cleanup.
FastAPI's session dependency cleanup uses its independent exit limiter.

Do not change connection or worker pool sizes. Increasing either pool only
moves the saturation point; constraining the entire request's concurrency also
queues uploads and external service calls unnecessarily. Do not close arbitrary
sessions in a routing wrapper: command reservation/finalization and dependency
cleanup own their transaction boundaries.

Application intake now performs tenant lookup, tenant binding, handler execution
and session cleanup in one worker call. It closes the session on success and
failure before returning to asynchronous code. Honeypots still avoid tenant
lookup. Unknown tenants still produce the same application 404 and metrics.

## Affected route inventory

The shared adapter covers the synchronous response-model routes in:

| Router | Responses covered |
| --- | --- |
| Public careers | Requisition listing and consent |
| Organization | Tenant creation, requisition list/create/publication |
| Candidates | Case list/detail/create/transition |
| Interviews | Interview list/create, interviewer list, feedback |
| Offers | Offer list/detail/create/approval |
| Audit | Tenant events and case timeline |
| Reporting | Pipeline report |
| Identity | Current actor |
| Retention | Policy read/write, legal hold read, purge |
| Calendar | Subscription create/list |
| Attachments | Policy, attachment list; upload was already asynchronous |
| Onboarding | Saga detail and retry/cancel commands |
| Webhooks | Administrative DTO responses and commands |

Health and raw `Response` endpoints use the same adapter for consistency; they
have no response-model validation gap. Already asynchronous endpoints retain
their execution path. Authentication checks use a separate session that closes
inside `resolve_actor`; they do not retain a connection while queuing the route.

This removes the shared **response validation** gap. Explicit transactional
handoffs in idempotency reservation/finalization and onboarding's locked-saga
dependency remain distinct from validation: their transactions must span those
operations for atomicity. They are not closed early by this change, and this
ADR does not claim general deadlock freedom for arbitrary dependency chains,
database row-lock contention, workers or external services.

## Constraints and verification

Endpoints must return fully materialized DTOs or response objects, not ORM
objects whose response validation would issue lazy database reads on the event
loop. Current endpoints construct their DTOs inside the worker. Keep heavy
custom response validators out of the event loop; new large responses should
be paginated or encoded within their worker before returning a response object.

Behavioral routing tests check worker/event-loop thread identities, response
validation and filtering, status/headers, OpenAPI, invalid responses and async
response passthrough. HTTP contention tests use 2 connections, 4 worker tokens
and 16 callers with a 1-second timeout; listing and apply also exercise the
default 15 connections / 40 tokens with 60 callers and a 10-second timeout.
Sixty exceeds the 55 callers needed to occupy 15 connections, 25 checkout
workers and 15 queued continuations. Application callers use distinct tenants
to isolate the shared-pool cycle from deliberate per-tenant audit serialization;
shortened pool timeouts must not measure audit throughput under coverage.
Only tests shorten timeouts. A checkout barrier holds the first wave of
tenant/membership reads until all worker tokens have attempted a connection;
this forces overlap without timing-dependent sleeps.
Application concurrency runs on PostgreSQL with the real app role, avoiding
SQLite's unrelated concurrent-writer locking. Tests create a disposable migrated
schema and restore the worker limiter and event listeners afterward.
Additional synthetic tenants and published requisitions are bulk-seeded by the
schema owner; all measured HTTP requests use the actual application role.

Rollback consists of reverting this change; no migration, configuration change
or dependency is required. The tradeoff is response validation CPU time on the
event loop; bounded DTO responses keep that work small.
