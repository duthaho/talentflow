# DUTH-67 RLS benchmark — isolated AC8 pass

All five reads pass the unchanged 10% p95 budget in the single approved corrected
isolated dispatch. The measured commit is
`167d0dce5ae0c9d42a5f1d57374e2b8ffdc16397`; only evidence and documentation change
after that SHA. Both earlier shared-host measurements and the failed checkout
dispatch remain preserved below. No measured run or sample was discarded.

## Isolated result

```sh
gh workflow run bench-rls.yml -R duthaho/talentflow -f ref=167d0dce5ae0c9d42a5f1d57374e2b8ffdc16397
```

[Run 47652787484, attempt 1](https://github.com/duthaho/talentflow/actions/runs/47652787484)
passed in 34 seconds, including setup and artifact upload. Its benchmark command:

```sh
uv run python -m scripts.bench_rls --runs 200 --warmup 50 --cases-per-tenant 2000 --output output/rls-benchmark/samples.json
```

| Read | Baseline p95 ms | RLS p95 ms | p95 delta | Result |
|---|---:|---:|---:|---|
| pipeline_board | 0.201 | 0.201 | -0.196% | PASS |
| candidate_timeline | 0.397 | 0.431 | +8.626% | PASS |
| interview_list | 1.507 | 1.543 | +2.342% | PASS |
| offer_approval_inbox | 0.903 | 0.929 | +2.809% | PASS |
| reporting_funnel | 0.515 | 0.524 | +1.643% | PASS |

These are rounded display values; the unrounded deltas in the artifact determine
the gate. The complete uploaded artifact is committed byte for byte:
[samples, SQL and embedded plans](DUTH-67-rls-isolated-samples.json),
[extracted plans](DUTH-67-rls-isolated-plans.json),
[runner metadata](DUTH-67-rls-isolated-runner.md), and
[workflow summary](DUTH-67-rls-isolated-summary.md).
The source SHA, five reads, and all 2,000 measured observations were verified.

The fresh GitHub-hosted Ubuntu 24.04 x86_64 runner reports four logical CPUs
(Intel Xeon 6975P-C). PostgreSQL is 17.12 Alpine. Load before and after was
`[1.36083984375, 0.44287109375, 0.15576171875]`. The same seed size, 200 samples per
role, 50 warmups, alternating AB/BA pairs, percentile calculation and timing
boundary are retained. This is the one authorized corrected measurement, with no
retries, gate changes or code changes after the pinned source. AC8 and the earlier
14-test E2E run now pass; prior failures remain evidence, not acceptance waivers.

## Earlier checkout failure (preserved)

PR #79 was rebased onto `main` at `f9f811d`, including DUTH-221 and DUTH-222.
The benchmark already interleaves baseline and RLS reads on every iteration,
alternating AB and BA pairs to balance execution order. Its timing, samples and
10% acceptance gate are unchanged.

The initial isolated workflow dispatch,
[run 47648220321](https://github.com/duthaho/talentflow/actions/runs/47648220321),
failed before source checkout. The author supplied short SHA `0161ab7`; checkout
interpreted it as a branch/tag pattern and `git fetch` exited 1. No migrations,
seeding or measured reads ran. No samples or runner artifact were created; the
upload step reported `No files were found with the provided path:
output/rls-benchmark/`. This is a setup failure, not a benchmark pass or a measured
regression. [Dispatch metadata](DUTH-67-rls-isolated-dispatch.json) preserves the
failure beside the two earlier measured runs. Phương-CTO subsequently authorized
exactly one corrected dispatch pinned to the full SHA, recorded above.

## Verification after rebasing

Implementation source: `0161ab71bc1bf1ee34709c0c00093f45a8dda43f`. Later evidence
commits only update documentation. The following are fresh results on the rebased
code, separate from the earlier shared-host benchmark and Python coverage run.

```text
uv run ruff format --check
398 files already formatted
uv run ruff check
All checks passed!
uv run python -m pytest tests/architecture/test_tenant_context.py --no-cov
7 passed in 1.41s
CI=true uv run python -m pytest tests/integration/test_tenant_rls.py tests/integration/test_careers_migration.py tests/integration/test_offer_read.py --no-cov
48 passed, 1 skipped, 2 warnings in 34.81s
npm run test:e2e -- hiring.spec.ts
Hiring checkpoint: 49.43 s
2 passed (1.6m)
```

The required real-role RLS tests have no skips; the optional skip is in the careers
migration suite. Index and policy roundtrips pass. The production backend and web
images built successfully. The local stack needed its RabbitMQ cookie ownership
corrected and its Grafana child restarted, as before; no infrastructure source
changed. The hiring scenario completed in 55.4 seconds, with its 120-second timeout
and zero retries unchanged.

```text
npm run test:e2e
Hiring checkpoint: 39.15 s
14 passed (12.3m)
```

The hiring scenario passed again in the full suite in 43.1 seconds. The full run
also passed browser authentication/session isolation, careers, feature-flag
outage/recovery, stale transitions, onboarding including real compensation and
admin retry (8.8 minutes), and webhook delivery/authorization. The hiring timeout
remains 120 seconds with zero retries. All run-owned containers and volumes were
removed after verification. E2E is passing; the isolated result above also clears
AC8 without changing the timeout, coverage or performance gate.

## Shared-host follow-up (preserved)

```sh
uv run python -m scripts.bench_rls --runs 200 --warmup 50 --cases-per-tenant 2000 --output docs/performance/DUTH-67-rls-indexed-samples.json
```

Source commit: `827848ecc7db4e4a234fb6c0a94502c5b8c335da`. Identical SQL, seed size,
200 measured samples per role, 50 warmups, role connections, timing boundary and
percentile method were retained. The follow-up adds comparative plans and host
load to the artifact; it does not change planner settings, vacuum the workload,
increase the budget, or exclude slow observations. It ran with no concurrent
verification started by this author. The host is still shared: its 1/5/15-minute
load averages were `[30.09619140625, 25.13232421875, 21.15771484375]` before and
`[27.26513671875, 24.93798828125, 21.22119140625]` after, on two logical CPUs. Absolute baseline
p95s rose from the initial 3–11 ms range to 17–34 ms. These conditions prevent a
causal claim that the remaining deltas are inherent RLS overhead; an idle runner
is needed to distinguish policy cost from scheduling and maintenance noise.
There is no acceptance waiver.

| Read | Baseline p50 ms | RLS p50 ms | Baseline p95 ms | RLS p95 ms | p95 delta | Result |
|---|---:|---:|---:|---:|---:|---|
| pipeline_board | 8.891 | 8.649 | 20.929 | 21.654 | +3.46% | within budget |
| candidate_timeline | 5.830 | 6.530 | 17.327 | 16.407 | -5.31% | within budget |
| interview_list | 13.675 | 13.509 | 34.475 | 37.932 | +10.03% | BLOCKED |
| offer_approval_inbox | 9.243 | 9.827 | 24.165 | 26.894 | +11.29% | BLOCKED |
| reporting_funnel | 10.783 | 10.932 | 29.586 | 33.761 | +14.11% | BLOCKED |

[Full follow-up samples and both role plans](DUTH-67-rls-indexed-samples.json)
are retained. The 10.03% interview result is above budget; it is not rounded down
to a pass. The script exited 1. The production single-table offer-list plan uses
`ix_offers_tenant_status_id` with both tenant and status index conditions, reads
26 rows in ID order, and has no Sort for either role. The joined representative
benchmark retains its hash join and sort for both roles. The index is a bounded
production-read optimization, not proof that the original relative gap was caused
by a missing RLS index. No speculative candidate/covering indexes are shipped.

## Initial run (preserved)

The first measured run failed AC8: offer approval inbox p95 regressed **38.61%**,
above the per-query 10% budget. The original samples and excerpts below are
retained unchanged.

## Reproduction and method

Run against disposable PostgreSQL with DATABASE_URL (app) and
MIGRATION_DATABASE_URL (owner/migrator) supplied through the environment:

```sh
uv run python -m scripts.bench_rls --runs 200 --warmup 50 --cases-per-tenant 2000
```

The script creates a run-unique schema, applies all migrations, seeds synthetic
10 tenants × 2,000 cases, plus 20,000 interviews, 20,000 offers and 20,000 audit
rows, analyzes the data and drops only its own schema on exit. Audit rows are
synthetic read-load fixtures, not a valid signed audit chain. Five representative
queries include explicit tenant predicates, as production does. Identical results
are asserted before timing. No forced planner options or disabled RLS are used.
The baseline connects as talentflow_migrator (owner with BYPASSRLS), the runtime as
talentflow_app with the production transaction context hook and FORCE RLS active.

Each query has 50 warmups and 200 measured runs per role, alternating which role
runs first. Concurrency is one measured read at a time. Timing uses
perf_counter_ns and includes query execution and result materialization, excluding
schema/seed setup, transaction/context setup and warmups. Percentiles use nearest
rank; regression = 100 × (RLS p95 / baseline p95 − 1).

Environment: PostgreSQL 17.12 Alpine, Python 3.13.18, Linux aarch64 Docker on a
shared build host. Base commit: `77321ed` with the DUTH-211 implementation working
tree applied. Full server version and CPU count are in the raw artifact. The
container had default Docker CPU/memory allocation (2 logical CPUs reported by
the benchmark process; Docker reports an 11.65 GiB memory ceiling). Other local verification was
running on the same host: this adds scheduling noise and limits interpretation;
it does not waive the failed acceptance threshold. The single authorized follow-up after investigation is recorded above; no runs
were selected to obtain a pass.

## Initial results

All times are milliseconds.

| Read | Baseline p50 | RLS p50 | Baseline p95 | RLS p95 | p95 delta | Result |
|---|---:|---:|---:|---:|---:|---|
| pipeline_board | 1.240 | 1.249 | 4.804 | 4.504 | -6.25% | within budget |
| candidate_timeline | 1.627 | 1.199 | 5.698 | 5.006 | -12.14% | within budget |
| interview_list | 2.940 | 3.408 | 10.740 | 10.769 | +0.27% | within budget |
| offer_approval_inbox | 1.934 | 2.052 | 4.047 | 5.610 | +38.61% | BLOCKED |
| reporting_funnel | 1.210 | 1.268 | 3.372 | 3.242 | -3.84% | within budget |

[Raw samples, SQL, environment and full plans](DUTH-67-rls-samples.json) are
committed for review. The benchmark exits 1 if any query exceeds the budget.

## Follow-up plan investigation

Both role plans inline `app_current_tenant()` into `NULLIF(current_setting(...), '')`.
The guard appears on a Result node with Actual Loops = 1, above the hash join,
not as a function scan or a per-row function filter inside an index scan.
Both roles estimate 40 joined rows versus 400 actual rows, use the same join
order, and retain tenant index conditions on both tables. No RLS-only lost index
condition or join-order regression was found.

The old schema lacked an index matching the production single-table inbox's
`tenant_id`, `status`, and `ORDER BY id LIMIT` shape. Revision `d211a002` adds
`offers(tenant_id, status, id)`; it benefits both roles. The joined representative
benchmark still prefers its hash join and sort, so its budget result must be
measured separately; this is not evidence that the new index alone removes the
original 38.61% gap. Candidate covering-index probes were not selected. An offer
covering probe became an index-only scan after vacuuming but retained the hash
join/sort; those extra indexes and vacuum changes are not shipped.

[Diagnostic plans for both roles and all variants](DUTH-67-inbox-plan-diagnostics.json)
are retained. These are single, cold EXPLAIN observations, not benchmark runs or
statistical evidence of inherent RLS overhead. The host had a load average above
20 with two logical CPUs during diagnosis. The once-only follow-up benchmark above
retained the original SQL, 200 samples, 50 warmups and 10% per-read gate, and added
both roles' plans plus host load to its artifact. No timing-method or planner
settings are relaxed.

The new index has its own upgrade / downgrade -1 / re-upgrade test, proving that
rows and FORCE RLS remain intact when only the index is rolled back. The older
policy roundtrip explicitly targets `d210a001` and still proves function/policy
removal and restoration.

## Original RLS plan excerpts



The offer inbox plan uses ix_offers_tenant_id and
ix_candidate_cases_tenant_id, with a hash join and top-N sort. Its additional RLS
check is a one-time filter. Tenant index access is retained, so this run does not
establish a lost-index root cause. Compare baseline and RLS planning/execution
time and scheduling variance on an otherwise idle host before proposing an index
or changing query shape. The pipeline board chooses its primary-key ordering
index with tenant filtering; detail uses the candidate PK and tenant/aggregate
audit index; the remaining three reads use tenant indexes. No test disables
sequential scans to manufacture index use.

### pipeline_board

```text
Limit  (cost=0.29..81.02 rows=26 width=51) (actual time=0.033..0.073 rows=26 loops=1)
  Buffers: shared hit=5
  ->  Result  (cost=0.29..1242.29 rows=400 width=51) (actual time=0.032..0.070 rows=26 loops=1)
        One-Time Filter: (NULLIF(current_setting('app.tenant_id'::text, true), ''::text) = 'bench-0'::text)
        Buffers: shared hit=5
        ->  Index Scan using candidate_cases_pkey on candidate_cases  (cost=0.29..1242.29 rows=400 width=51) (actual time=0.028..0.063 rows=26 loops=1)
              Filter: (((tenant_id)::text = 'bench-0'::text) AND ((stage)::text = 'applied'::text))
              Rows Removed by Filter: 100
              Buffers: shared hit=5
Planning Time: 0.141 ms
Execution Time: 0.101 ms
```

### candidate_timeline

```text
Limit  (cost=16.77..16.77 rows=1 width=80) (actual time=0.056..0.057 rows=1 loops=1)
  Buffers: shared hit=7
  ->  Sort  (cost=16.77..16.77 rows=1 width=80) (actual time=0.055..0.056 rows=1 loops=1)
        Sort Key: a.created_at, a.id
        Sort Method: quicksort  Memory: 25kB
        Buffers: shared hit=7
        ->  Result  (cost=0.71..16.76 rows=1 width=80) (actual time=0.048..0.050 rows=1 loops=1)
              One-Time Filter: (NULLIF(current_setting('app.tenant_id'::text, true), ''::text) = 'bench-0'::text)
              Buffers: shared hit=7
              ->  Nested Loop Left Join  (cost=0.71..16.76 rows=1 width=80) (actual time=0.044..0.046 rows=1 loops=1)
                    Buffers: shared hit=7
                    ->  Index Scan using candidate_cases_pkey on candidate_cases c  (cost=0.29..8.31 rows=1 width=45) (actual time=0.024..0.024 rows=1 loops=1)
                          Index Cond: ((id)::text = 'bench-0-case-00000'::text)
                          Filter: ((tenant_id)::text = 'bench-0'::text)
                          Buffers: shared hit=3
                    ->  Result  (cost=0.41..8.43 rows=1 width=70) (actual time=0.019..0.020 rows=1 loops=1)
                          One-Time Filter: (NULLIF(current_setting('app.tenant_id'::text, true), ''::text) = 'bench-0'::text)
                          Buffers: shared hit=4
                          ->  Index Scan using ix_audit_events_tenant_aggregate_created on audit_events a  (cost=0.41..8.43 rows=1 width=70) (actual time=0.017..0.018 rows=1 loops=1)
                                Index Cond: (((tenant_id)::text = 'bench-0'::text) AND ((aggregate_type)::text = 'candidate_case'::text) AND ((aggregate_id)::text = 'bench-0-case-00000'::text))
                                Buffers: shared hit=4
Planning Time: 0.273 ms
Execution Time: 0.138 ms
```

### interview_list

```text
Limit  (cost=211.53..211.60 rows=26 width=52) (actual time=2.511..2.516 rows=26 loops=1)
  Buffers: shared hit=81
  ->  Sort  (cost=211.53..212.03 rows=200 width=52) (actual time=2.510..2.513 rows=26 loops=1)
        Sort Key: i.scheduled_at, i.id
        Sort Method: top-N heapsort  Memory: 28kB
        Buffers: shared hit=81
        ->  Result  (cost=119.58..205.83 rows=200 width=52) (actual time=0.995..2.162 rows=2000 loops=1)
              One-Time Filter: (NULLIF(current_setting('app.tenant_id'::text, true), ''::text) = 'bench-0'::text)
              Buffers: shared hit=81
              ->  Hash Join  (cost=119.58..205.83 rows=200 width=52) (actual time=0.991..1.960 rows=2000 loops=1)
                    Hash Cond: ((i.candidate_case_id)::text = (c.id)::text)
                    Buffers: shared hit=81
                    ->  Index Scan using ix_interviews_tenant_id on interviews i  (cost=0.29..81.29 rows=2000 width=59) (actual time=0.019..0.322 rows=2000 loops=1)
                          Index Cond: ((tenant_id)::text = 'bench-0'::text)
                          Buffers: shared hit=34
                    ->  Hash  (cost=94.29..94.29 rows=2000 width=47) (actual time=0.952..0.952 rows=2000 loops=1)
                          Buckets: 2048  Batches: 1  Memory Usage: 171kB
                          Buffers: shared hit=47
                          ->  Index Scan using ix_candidate_cases_tenant_id on candidate_cases c  (cost=0.29..94.29 rows=2000 width=47) (actual time=0.015..0.429 rows=2000 loops=1)
                                Index Cond: ((tenant_id)::text = 'bench-0'::text)
                                Buffers: shared hit=47
Planning:
  Buffers: shared hit=12
Planning Time: 0.424 ms
Execution Time: 2.663 ms
```

### offer_approval_inbox

```text
Limit  (cost=193.90..193.96 rows=26 width=47) (actual time=1.499..1.503 rows=26 loops=1)
  Buffers: shared hit=83
  ->  Sort  (cost=193.90..194.00 rows=40 width=47) (actual time=1.498..1.500 rows=26 loops=1)
        Sort Key: o.id
        Sort Method: top-N heapsort  Memory: 28kB
        Buffers: shared hit=83
        ->  Result  (cost=93.58..192.83 rows=40 width=47) (actual time=0.674..1.374 rows=400 loops=1)
              One-Time Filter: (NULLIF(current_setting('app.tenant_id'::text, true), ''::text) = 'bench-0'::text)
              Buffers: shared hit=83
              ->  Hash Join  (cost=93.58..192.83 rows=40 width=47) (actual time=0.670..1.328 rows=400 loops=1)
                    Hash Cond: ((c.id)::text = (o.candidate_case_id)::text)
                    Buffers: shared hit=83
                    ->  Index Scan using ix_candidate_cases_tenant_id on candidate_cases c  (cost=0.29..94.29 rows=2000 width=37) (actual time=0.015..0.390 rows=2000 loops=1)
                          Index Cond: ((tenant_id)::text = 'bench-0'::text)
                          Buffers: shared hit=47
                    ->  Hash  (cost=88.29..88.29 rows=400 width=64) (actual time=0.644..0.645 rows=400 loops=1)
                          Buckets: 1024  Batches: 1  Memory Usage: 47kB
                          Buffers: shared hit=36
                          ->  Index Scan using ix_offers_tenant_id on offers o  (cost=0.29..88.29 rows=400 width=64) (actual time=0.016..0.495 rows=400 loops=1)
                                Index Cond: ((tenant_id)::text = 'bench-0'::text)
                                Filter: ((status)::text = 'pending_approval'::text)
                                Rows Removed by Filter: 1600
                                Buffers: shared hit=36
Planning:
  Buffers: shared hit=12
Planning Time: 0.463 ms
Execution Time: 1.602 ms
```

### reporting_funnel

```text
Sort  (cost=104.40..104.41 rows=5 width=16) (actual time=1.046..1.047 rows=5 loops=1)
  Sort Key: stage
  Sort Method: quicksort  Memory: 25kB
  Buffers: shared hit=47
  ->  HashAggregate  (cost=104.29..104.34 rows=5 width=16) (actual time=1.026..1.027 rows=5 loops=1)
        Group Key: stage
        Batches: 1  Memory Usage: 24kB
        Buffers: shared hit=47
        ->  Result  (cost=0.29..94.29 rows=2000 width=8) (actual time=0.032..0.646 rows=2000 loops=1)
              One-Time Filter: (NULLIF(current_setting('app.tenant_id'::text, true), ''::text) = 'bench-0'::text)
              Buffers: shared hit=47
              ->  Index Scan using ix_candidate_cases_tenant_id on candidate_cases  (cost=0.29..94.29 rows=2000 width=8) (actual time=0.028..0.463 rows=2000 loops=1)
                    Index Cond: ((tenant_id)::text = 'bench-0'::text)
                    Buffers: shared hit=47
Planning Time: 0.130 ms
Execution Time: 1.091 ms
```


## Verification after the index change

```text
uv run ruff format --check .
386 files already formatted
uv run ruff check .
All checks passed!
CI=true uv run python -m pytest tests/integration/test_tenant_rls.py tests/architecture/test_tenant_context.py tests/integration/test_careers_migration.py tests/integration/test_offer_read.py --no-cov
55 passed, 1 skipped, 2 warnings in 83.53s (0:01:23)
uv run python -m pytest --maxfail=1 --durations=15
Required test coverage of 85.0% reached. Total coverage: 89.57%
923 passed, 32 skipped, 5 warnings in 3195.52s (0:53:15)
docker build --tag talentflow:duth211-inbox-7ace .
#15 DONE 183.9s
```

The full run supplied the real app/worker/migrator URLs and ran the required RLS
suite without skips. Other skips remain the existing optional gates. Both the
index-only and full-policy rollback paths passed. E2E was not rerun in this
follow-up: the coordinator routed its pre-existing timing flake to DUTH-221 and
requires that fix to merge before rebasing and repeating hiring on PR #79.
AC8 remains blocked independently of that E2E dependency.
