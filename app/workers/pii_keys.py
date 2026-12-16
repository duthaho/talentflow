"""Explicit tenant key provisioning and short-lived operator maintenance."""

import argparse
import unicodedata
from uuid import UUID

from sqlalchemy import select

import app.shared.models  # noqa: F401
from app.modules.candidates.infrastructure.pii_rotation import (
    TenantKeysDestroyed,
    destroy,
    finalize,
    lock_tenant,
    rotate,
)
from app.modules.organization.persistence import Tenant
from app.shared.crypto.factory import build_key_service, build_operator_key_service
from app.shared.database import DatabaseRole, build_session_factory
from app.shared.settings import Settings
from app.shared.tenant_context import bind_tenant


def operator_id(value):
    if (
        not value.strip()
        or len(value) > 128
        or any(unicodedata.category(c).startswith("C") for c in value)
    ):
        raise argparse.ArgumentTypeError("Operator id must be 1-128 printable characters")
    return value


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    provision = commands.add_parser("provision")
    group = provision.add_mutually_exclusive_group(required=True)
    group.add_argument("--all", action="store_true")
    group.add_argument("--tenant", type=UUID)
    for name in ("rotate", "finalize-rotation", "destroy-tenant"):
        command = commands.add_parser(name)
        command.add_argument("--tenant", type=UUID, required=True)
        command.add_argument("--operator", type=operator_id, required=True)
    args = parser.parse_args(argv)
    tenant = str(args.tenant) if args.tenant else None
    if args.command == "destroy-tenant":
        try:
            confirmation = input(f"Type tenant UUID {tenant} to destroy both keys permanently: ")
        except EOFError:
            parser.error("Tenant UUID confirmation required")
        if confirmation != tenant:
            parser.error("Tenant UUID confirmation did not match")
    settings = Settings()
    service = (
        build_key_service(settings, provision=True)
        if args.command == "provision"
        else build_operator_key_service(
            settings, "tf-tenant-purge" if args.command == "destroy-tenant" else "tf-key-rotate"
        )
    )
    # Bind the selected tenant on the restricted app role, never use bypass DB credentials.
    sessions = build_session_factory(settings.database_url, role=DatabaseRole.APP)
    try:
        with sessions() as session:
            if args.command == "provision":
                query = select(Tenant.id)
                if tenant:
                    query = query.where(Tenant.id == tenant)
                ids = session.scalars(query).all()
                if tenant and not ids:
                    parser.error("Tenant not found")
                session.commit()
                skipped = 0
                for tenant_id in ids:
                    try:
                        with session.begin():
                            bind_tenant(session, tenant_id)
                            # Share the operator lock and destruction guard so a
                            # concurrent destroy cannot be followed by recreation.
                            lock_tenant(session, tenant_id)
                            service.provision_tenant_keys(tenant_id)
                    except TenantKeysDestroyed as error:
                        if tenant:
                            parser.error(str(error))
                        skipped += 1
                print(f"Skipped destroyed tenants: {skipped}")
                return 0
            with session.begin():
                bind_tenant(session, tenant)
                if args.command == "rotate":
                    version = rotate(session, service, tenant, operator=args.operator)
                elif args.command == "finalize-rotation":
                    version = finalize(
                        session,
                        service,
                        tenant,
                        grace_seconds=settings.pii_rewrap_grace_seconds,
                        operator=args.operator,
                    )
                else:
                    destroy(session, service, tenant, operator=args.operator)
                    print("Both tenant keys deleted and verified absent")
                    return 0
            print(f"KEK version: {version}")
            return 0
    finally:
        service.close()
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    raise SystemExit(main())
