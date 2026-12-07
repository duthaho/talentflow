"""AC8: run only against a disposable PostgreSQL database, never production.

Uses a run-owned migrated schema and removes it on exit. No live data is changed.
DATABASE_URL and MIGRATION_DATABASE_URL must name app and migrator connections.
"""

import argparse
import json
import math
import os
import platform
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from time import perf_counter_ns
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

# Support both `python scripts/bench_rls.py` and `python -m scripts.bench_rls`.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.shared.models import Base  # noqa: E402
from app.shared.tenant_context import bind_tenant, install_tenant_context  # noqa: E402

QUERIES = {
    "pipeline_board": "SELECT id, first_name, last_name, stage, version FROM candidate_cases WHERE tenant_id=:tenant AND stage='applied' ORDER BY id LIMIT 26",
    "candidate_timeline": "SELECT c.id, c.first_name, c.stage, a.action, a.created_at FROM candidate_cases c LEFT JOIN audit_events a ON a.tenant_id=c.tenant_id AND a.aggregate_id=c.id AND a.aggregate_type='candidate_case' WHERE c.tenant_id=:tenant AND c.id=:case ORDER BY a.created_at,a.id LIMIT 50",
    "interview_list": "SELECT i.id, i.scheduled_at, c.first_name, c.last_name FROM interviews i JOIN candidate_cases c ON c.id=i.candidate_case_id AND c.tenant_id=i.tenant_id WHERE i.tenant_id=:tenant ORDER BY i.scheduled_at,i.id LIMIT 26",
    "offer_approval_inbox": "SELECT o.id, o.title, o.annual_salary, o.approval_step, c.first_name FROM offers o JOIN candidate_cases c ON c.id=o.candidate_case_id AND c.tenant_id=o.tenant_id WHERE o.tenant_id=:tenant AND o.status='pending_approval' ORDER BY o.id LIMIT 26",
    "reporting_funnel": "SELECT stage,count(*) FROM candidate_cases WHERE tenant_id=:tenant GROUP BY stage ORDER BY stage",
}


def seed(connection, count):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    for tenant_index in range(10):
        tenant = f"bench-{tenant_index}"
        user = f"bench-user-{tenant_index}"
        job = f"bench-job-{tenant_index}"
        connection.execute(
            Base.metadata.tables["tenants"].insert(), dict(id=tenant, name="Synthetic", slug=tenant)
        )
        connection.execute(Base.metadata.tables["users"].insert(), dict(id=user))
        connection.execute(
            Base.metadata.tables["requisitions"].insert(),
            dict(
                id=job,
                tenant_id=tenant,
                title="Engineer",
                department="Engineering",
                created_by=user,
            ),
        )
        cases, interviews, offers, audits = [], [], [], []
        for n in range(count):
            case = f"{tenant}-case-{n:05}"
            stage = ("applied", "screening", "interview", "offer", "hired")[n % 5]
            cases.append(
                dict(
                    id=case,
                    tenant_id=tenant,
                    requisition_id=job,
                    first_name="Synthetic",
                    last_name="Candidate",
                    email=f"{case}@example.test",
                    source="staff",
                    stage=stage,
                    created_by=user,
                )
            )
            interviews.append(
                dict(
                    id=f"{tenant}-interview-{n:05}",
                    tenant_id=tenant,
                    candidate_case_id=case,
                    interviewer_id=user,
                    scheduled_at=now + timedelta(minutes=n),
                    created_by=user,
                )
            )
            offers.append(
                dict(
                    id=f"{tenant}-offer-{n:05}",
                    tenant_id=tenant,
                    candidate_case_id=case,
                    title="Engineer",
                    annual_salary=100000,
                    currency="USD",
                    status="pending_approval" if n % 5 == 3 else "approved",
                    created_by=user,
                )
            )
            audits.append(
                dict(
                    id=f"{tenant}-audit-{n:05}",
                    tenant_id=tenant,
                    seq=n + 1,
                    prev_hash="0" * 64,
                    hash="0" * 64,
                    actor_id=user,
                    action="synthetic.seed",
                    aggregate_type="candidate_case",
                    aggregate_id=case,
                    correlation_id=case,
                    created_at=now + timedelta(minutes=n),
                    metadata_json={},
                )
            )
        for table, rows in [
            ("candidate_cases", cases),
            ("interviews", interviews),
            ("offers", offers),
            ("audit_events", audits),
        ]:
            connection.execute(Base.metadata.tables[table].insert(), rows)


def percentile(samples, p):
    return sorted(samples)[math.ceil(p * len(samples)) - 1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("output/rls-benchmark.json"))
    parser.add_argument("--runs", type=int, default=200)
    parser.add_argument("--warmup", type=int, default=50)
    parser.add_argument("--cases-per-tenant", type=int, default=2000)
    args = parser.parse_args()
    if args.runs < 200 or args.cases_per_tenant < 2000:
        parser.error("AC8 requires at least 200 runs and 2000 cases per tenant")
    schema = "bench_" + uuid4().hex
    admin = create_engine(os.environ["MIGRATION_DATABASE_URL"])
    engines = []
    try:
        with admin.begin() as c:
            c.execute(text(f"CREATE SCHEMA {schema}"))
        for env in ("MIGRATION_DATABASE_URL", "DATABASE_URL"):
            engines.append(
                create_engine(
                    make_url(os.environ[env]).update_query_dict(
                        {"options": f"-csearch_path={schema}"}
                    )
                )
            )
        baseline, app = engines
        config = Config()
        config.set_main_option("script_location", "migrations")
        migration_url = os.environ["MIGRATION_DATABASE_URL"]
        try:
            os.environ["MIGRATION_DATABASE_URL"] = baseline.url.render_as_string(
                hide_password=False
            )
            command.upgrade(config, "head")
        finally:
            os.environ["MIGRATION_DATABASE_URL"] = migration_url
        with baseline.begin() as c:
            seed(c, args.cases_per_tenant)
            c.execute(text("ANALYZE"))
        factory = sessionmaker(app)
        install_tenant_context(factory)
        results = {}
        host_load_before = os.getloadavg()
        with baseline.connect() as owner, factory() as session:
            bind_tenant(session, "bench-0")
            runtime = session.connection()
            assert owner.scalar(text("SELECT current_user")) == "talentflow_migrator"
            assert runtime.scalar(text("SELECT current_user")) == "talentflow_app"
            version = owner.scalar(text("SELECT version()"))
            params = {"tenant": "bench-0", "case": "bench-0-case-00000"}
            for name, sql in QUERIES.items():
                statement = text(sql)
                assert (
                    owner.execute(statement, params).all()
                    == runtime.execute(statement, params).all()
                )
                samples = {"baseline": [], "rls": []}
                for n in range(args.warmup + args.runs):
                    for label, connection in (
                        [("baseline", owner), ("rls", runtime)]
                        if n % 2 == 0
                        else [("rls", runtime), ("baseline", owner)]
                    ):
                        start = perf_counter_ns()
                        connection.execute(statement, params).all()
                        elapsed = (perf_counter_ns() - start) / 1e6
                        if n >= args.warmup:
                            samples[label].append(elapsed)
                result = {"samples_ms": samples}
                for label in samples:
                    result[label] = {
                        "p50_ms": percentile(samples[label], 0.5),
                        "p95_ms": percentile(samples[label], 0.95),
                    }
                result["p95_delta_percent"] = 100 * (
                    result["rls"]["p95_ms"] / result["baseline"]["p95_ms"] - 1
                )
                result["explain"] = "\n".join(
                    runtime.scalars(text("EXPLAIN (ANALYZE, BUFFERS) " + sql), params)
                )
                result["baseline_explain"] = "\n".join(
                    owner.scalars(text("EXPLAIN (ANALYZE, BUFFERS) " + sql), params)
                )
                result["plans_json"] = {
                    role: connection.scalar(
                        text("EXPLAIN (ANALYZE, BUFFERS, VERBOSE, FORMAT JSON) " + sql), params
                    )
                    for role, connection in (("baseline", owner), ("rls", runtime))
                }
                results[name] = result
                print(
                    f"{name}: baseline p95 {result['baseline']['p95_ms']:.3f} ms; RLS p95 {result['rls']['p95_ms']:.3f} ms; delta {result['p95_delta_percent']:+.2f}%",
                    flush=True,
                )
            production_offer_list_plans = {
                role: connection.scalar(
                    text(
                        "EXPLAIN (ANALYZE, BUFFERS, VERBOSE, FORMAT JSON) SELECT * FROM offers WHERE tenant_id=:tenant AND status='pending_approval' ORDER BY id LIMIT 26"
                    ),
                    params,
                )
                for role, connection in (("baseline", owner), ("rls", runtime))
            }
        artifact = dict(
            host_load_before=host_load_before,
            host_load_after=os.getloadavg(),
            production_offer_list_plans=production_offer_list_plans,
            commit=subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(),
            postgres=version,
            machine=platform.platform(),
            cpus=os.cpu_count(),
            runs=args.runs,
            warmup=args.warmup,
            tenants=10,
            cases_per_tenant=args.cases_per_tenant,
            percentile="nearest rank",
            timing="query and result materialization; setup/context/warmup excluded; concurrency 1",
            queries=QUERIES,
            results=results,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(artifact, indent=2) + "\n")
        return int(any(r["p95_delta_percent"] > 10 for r in results.values()))
    finally:
        for engine in engines:
            engine.dispose()
        with admin.begin() as c:
            c.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        admin.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
