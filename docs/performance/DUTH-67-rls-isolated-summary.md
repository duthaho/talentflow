## Per-read p95 (milliseconds)

| Read | Baseline | RLS | Delta | Budget |
|---|---:|---:|---:|---|
| pipeline_board | 0.201 | 0.201 | -0.196% | PASS |
| candidate_timeline | 0.397 | 0.431 | +8.626% | PASS |
| interview_list | 1.507 | 1.543 | +2.342% | PASS |
| offer_approval_inbox | 0.903 | 0.929 | +2.809% | PASS |
| reporting_funnel | 0.515 | 0.524 | +1.643% | PASS |

Measured commit: `167d0dce5ae0c9d42a5f1d57374e2b8ffdc16397`
Runs: 200; warmup: 50; tenants: 10; cases/tenant: 2000.
Load before: [1.36083984375, 0.44287109375, 0.15576171875]; after: [1.36083984375, 0.44287109375, 0.15576171875].
Any unrounded delta above 10% fails the benchmark; no retries or discarded samples.
