"""Transaction-local PostgreSQL context; never derive trust from request headers."""

import re

from sqlalchemy import event, text
from sqlalchemy.orm import Session, sessionmaker

# Tenant keys are String(36): UUIDs in production, slug-like keys in local fixtures.
_TENANT_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,35}\Z")
_SET_TENANT = text("SELECT set_config('app.tenant_id', :tenant_id, true)")


def _validate(tenant_id: str) -> str:
    if not isinstance(tenant_id, str) or not _TENANT_ID.fullmatch(tenant_id):
        raise ValueError("Invalid tenant identifier")
    return tenant_id


def bind_tenant(session: Session, tenant_id: str) -> None:
    """Bind a validated tenant, including when a public lookup already began a transaction."""
    tenant_id = _validate(tenant_id)
    request = session.info.get("event_request")
    verified_tenant = getattr(request.state, "tenant_id", None) if request is not None else None
    if verified_tenant is not None and verified_tenant != tenant_id:
        raise ValueError("Cannot rebind a verified request to another tenant")
    session.info["tenant_id"] = tenant_id
    if session.in_transaction() and session.get_bind().dialect.name == "postgresql":
        session.connection().execute(_SET_TENANT, {"tenant_id": tenant_id})


def install_tenant_context(factory: sessionmaker[Session]) -> None:
    """Register on this API factory only; worker factories retain their explicit bypass."""

    @event.listens_for(factory, "after_begin")
    def after_begin(session, transaction, connection):
        if connection.dialect.name != "postgresql":
            return
        request = session.info.get("event_request")
        tenant_id = (
            getattr(request.state, "tenant_id", None) if request is not None else None
        ) or session.info.get("tenant_id")
        connection.execute(_SET_TENANT, {"tenant_id": _validate(tenant_id) if tenant_id else ""})
