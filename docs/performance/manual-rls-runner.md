# Manual RLS benchmark runner

`bench-rls.yml` runs only through `workflow_dispatch` on a fresh GitHub-hosted
Ubuntu 24.04 runner with its own PostgreSQL 17.12 Alpine service. It intentionally
does not run on pull requests or pushes: a performance acceptance measurement
should be explicit, avoid competing CI jobs on the same runner, and preserve every
result rather than retry until the 10% p95 budget passes. Hosting reduces local
shared-host contention; runner hardware and load are still recorded for review.

After the workflow merges to the default branch, use Actions → **RLS benchmark
(manual)** → **Run workflow**, leave the workflow branch as `main`, and set the
`ref` input to the branch, tag or commit to measure. With GitHub CLI:

```sh
gh workflow run bench-rls.yml --ref main -f ref=main
gh run list --workflow bench-rls.yml --limit 5
gh run view RUN_ID
gh run download RUN_ID --dir output/isolated-rls
```

The selected ref must contain `scripts/bench_rls.py`, the RLS migrations and tenant
context implementation from DUTH-211. At introduction, `main` does not yet have
them; selecting it fails explicitly instead of reporting a false benchmark pass.
Once that code lands, `ref=main` measures the merged implementation. A branch
containing those files can be measured earlier by setting the `ref` input to that
branch while keeping the workflow branch on `main`. Record the measured commit
from the summary, not just the workflow's commit. Only dispatch code you trust:
the selected ref executes on the disposable runner.

The job reuses the stage-1 role bootstrap, migrates to head as
`talentflow_migrator`, then runs exactly:

```sh
uv run python -m scripts.bench_rls --runs 200 --warmup 50 --cases-per-tenant 2000 \
  --output output/rls-benchmark/samples.json
```

The job summary contains CPU model/count, memory, host load, measured commit and
the five reads' baseline/RLS p95s, deltas and verdicts. Each run retains its raw
samples (including embedded plans), extracted `plans.json`, `runner.md` and
`summary.md` for 30 days. Download evidence for permanent acceptance records.
An unrounded per-read delta above 10% keeps the job failed; summary generation
and artifact upload still run. Setup failures retain runner metadata but do not
claim samples exist. Do not discard failing runs or weaken the budget.

No repository or environment secrets are required. Existing CI-only variables are
`POSTGRES_PASSWORD`, `POSTGRES_APP_PASSWORD`, `POSTGRES_WORKER_PASSWORD`,
`POSTGRES_MIGRATOR_PASSWORD`, `DATABASE_URL` and `MIGRATION_DATABASE_URL`; their
values are disposable service credentials, never production credentials. No new
application variables are introduced. The token has only `contents: read`, checkout
does not persist credentials, and dependency caching is disabled for arbitrary
selected refs. `ci.yml` is unchanged.

Rollback: disable this workflow in Actions, or revert the workflow and this note.
It creates no persistent infrastructure and never accesses shared databases.
