from __future__ import annotations

import logging
from collections.abc import Generator
from enum import StrEnum
from typing import Annotated

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import StaticPool


class Base(DeclarativeBase):
    pass


class DatabaseRole(StrEnum):
    APP = "talentflow_app"
    WORKER = "talentflow_worker"
    MIGRATOR = "talentflow_migrator"


class DatabaseWorker(StrEnum):
    OUTBOX_RELAY = "outbox-relay"
    NOTIFICATION = "notification-worker"
    WEBHOOK = "webhook-worker"
    ONBOARDING = "onboarding-worker"
    RETENTION = "retention-worker"
    PII_BACKFILL = "pii-backfill"
    PII_REWRAP = "pii-rewrap"
    AUDIT_VERIFY = "audit-verify"
    WEBHOOK_SECRET_REWRAP = "webhook-secret-rewrap"


logger = logging.getLogger(__name__)


def build_engine(
    database_url: str,
    *,
    role: DatabaseRole = DatabaseRole.APP,
    worker: DatabaseWorker | None = None,
):
    if not isinstance(role, DatabaseRole):
        raise ValueError("A registered DatabaseRole is required")
    if role is DatabaseRole.WORKER and not isinstance(worker, DatabaseWorker):
        raise ValueError("A registered worker is required for bypass engines")
    if role is not DatabaseRole.WORKER and worker is not None:
        raise ValueError("Only worker engines accept a worker identity")
    options: dict[str, object] = {}
    if database_url.startswith("sqlite"):
        options = {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    # application_name labels operations; the PostgreSQL role is the audit identity.
    application_name = f"talentflow-{worker.value}" if worker else f"talentflow-{role.name.lower()}"
    if database_url.startswith("postgresql"):
        options["connect_args"] = {"application_name": application_name}
    engine = create_engine(database_url, future=True, hide_parameters=True, **options)
    if worker:
        logger.info(
            "db.bypass_engine_opened",
            extra={
                "event": "db.bypass_engine_opened",
                "role": role.value,
                "worker": worker.value,
                "application_name": application_name,
            },
        )
    return engine


def build_session_factory(
    database_url: str, *, role: DatabaseRole, worker: DatabaseWorker | None = None
) -> sessionmaker[Session]:
    return sessionmaker(
        bind=build_engine(database_url, role=role, worker=worker),
        autoflush=False,
        expire_on_commit=False,
    )


def check_app_role(engine) -> None:
    from app.shared.observability import app_role_bypasses_rls

    if engine.dialect.name != "postgresql":
        app_role_bypasses_rls.set(0)
        return
    with engine.connect() as connection:
        superuser, bypass = connection.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
    if superuser:
        raise RuntimeError("The API must not connect as a PostgreSQL superuser")
    app_role_bypasses_rls.set(int(bypass))
    if bypass:
        logger.warning("db.app_role_bypasses_rls", extra={"event": "db.app_role_bypasses_rls"})


def get_session(request: Request) -> Generator[Session]:
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    with session_factory() as session:
        session.info["event_request"] = request
        yield session


SessionDep = Annotated[Session, Depends(get_session)]


def forbidden(detail: str) -> HTTPException:
    return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=detail)
