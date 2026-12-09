"""Resumable tenant DEK rewrap, using only the tf-rewrap AppRole."""

import argparse
from uuid import UUID

import app.shared.models  # noqa: F401
from app.modules.candidates.infrastructure.pii_rotation import audit, remaining, rewrap_batch
from app.shared.crypto.factory import build_key_service
from app.shared.database import DatabaseRole, DatabaseWorker, build_session_factory
from app.shared.worker_settings import WorkerSettings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", type=UUID, required=True)
    parser.add_argument(
        "--version", type=int, required=True, help="Version printed by pii_keys rotate"
    )
    parser.add_argument("--batch-size", type=int, default=100)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args(argv)
    if args.version < 1 or args.batch_size < 1:
        parser.error("Version and batch size must be positive")
    tenant = str(args.tenant)
    settings = WorkerSettings()
    sessions = build_session_factory(
        settings.database_url, role=DatabaseRole.WORKER, worker=DatabaseWorker.PII_REWRAP
    )
    service = None
    try:
        if not args.verify:
            service = build_key_service(settings)
        with sessions() as session:
            total = 0
            if not args.verify:
                while True:
                    with session.begin():
                        count = rewrap_batch(
                            session, service, tenant, args.version, batch_size=args.batch_size
                        )
                    total += count
                    if not count:
                        break
            with session.begin():
                count = remaining(session, tenant, args.version)
                if not args.verify and not count:
                    audit(
                        session,
                        tenant,
                        "pii.dek.rewrap_completed",
                        operator="pii-rewrap",
                        version=args.version,
                        remaining=0,
                        count=total,
                    )
            print(f"DEKs below version {args.version}: {count}")
            return int(bool(count))
    finally:
        if service is not None:
            service.close()
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    raise SystemExit(main())
