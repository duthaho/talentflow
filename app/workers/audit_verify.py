"""Read-only integrity verification: python -m app.workers.audit_verify."""

import argparse

from sqlalchemy import select
from sqlalchemy.orm import Session

import app.shared.models  # noqa: F401
from app.modules.audit.infrastructure.chain import verify_tenant
from app.modules.audit.infrastructure.models import AuditChainHead, AuditEvent
from app.shared.database import build_engine
from app.shared.settings import settings


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tenant", help="Verify only this tenant ID")
    args = parser.parse_args(argv)
    engine = build_engine(settings.database_url)
    broken = False
    try:
        # All row/head reads must see the same snapshot during concurrent appends.
        if engine.dialect.name == "postgresql":
            engine = engine.execution_options(isolation_level="REPEATABLE READ")
        with Session(engine) as session, session.begin():
            tenants = (
                [args.tenant]
                if args.tenant
                else session.scalars(
                    select(AuditEvent.tenant_id).union(select(AuditChainHead.tenant_id))
                ).all()
            )
            for tenant in tenants:
                result = verify_tenant(session, tenant)
                if result:
                    seq, reason = result
                    print(f"tenant={tenant} seq={seq}: {reason}")
                    broken = True
                else:
                    print(f"tenant={tenant}: intact")
    finally:
        engine.dispose()
    return 1 if broken else 0


if __name__ == "__main__":
    raise SystemExit(main())
