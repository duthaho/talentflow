"""Provision existing tenants explicitly; no rotation or destructive CLI in this release."""

import argparse

from sqlalchemy import select

from app.modules.organization.persistence import Tenant
from app.shared.crypto.factory import build_key_service
from app.shared.database import DatabaseRole, build_session_factory
from app.shared.settings import Settings


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["provision"])
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true")
    group.add_argument("--tenant")
    args = parser.parse_args()
    settings = Settings()
    service = build_key_service(settings, provision=True)
    # This command reads tenant metadata only; it needs no worker bypass credential.
    sessions = build_session_factory(settings.database_url, role=DatabaseRole.APP)
    try:
        with sessions() as session:
            query = select(Tenant.id)
            if args.tenant:
                query = query.where(Tenant.id == args.tenant)
            ids = session.scalars(query).all()
            if args.tenant and not ids:
                parser.error("Tenant not found")
            for tenant_id in ids:
                service.provision_tenant_keys(tenant_id)
    finally:
        service.close()
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    main()
