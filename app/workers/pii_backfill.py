"""Expand-stage backfill. Uses tf-backfill AppRole and the worker database role."""

import argparse

from sqlalchemy import func, inspect, select

from app.modules.candidates.infrastructure.pii_backfill import backfill_batch, incomplete_cases
from app.shared.crypto.factory import build_key_service
from app.shared.database import DatabaseRole, DatabaseWorker, build_session_factory
from app.shared.worker_settings import WorkerSettings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--tenant")
    parser.add_argument("--batch-size", type=int, default=100)
    args = parser.parse_args(argv)
    if args.batch_size < 1:
        parser.error("Batch size must be positive")
    settings = WorkerSettings()
    sessions = build_session_factory(
        settings.database_url, role=DatabaseRole.WORKER, worker=DatabaseWorker.PII_BACKFILL
    )
    service = None
    try:
        with sessions() as session:
            if "email" not in {
                column["name"] for column in inspect(session.bind).get_columns("candidate_cases")
            }:
                print(
                    "Backfill is retired after d68a002; restore a pre-contract backup to roll back"
                )
                return 2
            if args.verify:
                count = session.scalar(
                    select(func.count()).select_from(incomplete_cases(args.tenant).subquery())
                )
                print(f"Incomplete live candidates: {count}")
                return 1 if count else 0
            service = build_key_service(settings)
            total = 0
            while True:
                with session.begin():
                    count = backfill_batch(
                        session, service, batch_size=args.batch_size, tenant_id=args.tenant
                    )
                total += count
                if not count:
                    break
            print(f"Backfilled candidates: {total}; run --verify after concurrent writers finish")
            return 0
    finally:
        if service is not None:
            service.close()
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    raise SystemExit(main())
