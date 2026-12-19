"""APP-role composition helpers; no worker credential or key-service imports."""

import hashlib
from contextlib import contextmanager

from sqlalchemy import text

from app.shared.database import DatabaseRole, build_session_factory
from app.shared.tenant_context import install_tenant_context


def build_search_sessions(database_url):
    sessions = build_session_factory(database_url, role=DatabaseRole.APP)
    engine = sessions.kw["bind"]
    try:
        with engine.connect() as connection:
            if engine.dialect.name == "postgresql":
                superuser, bypass = connection.execute(
                    text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
                ).one()
                if superuser or bypass:
                    raise RuntimeError("Search requires a non-superuser NOBYPASSRLS role")
    except Exception:
        engine.dispose()
        raise
    install_tenant_context(sessions)
    return sessions


@contextmanager
def advisory_lock(engine, name):
    key = int.from_bytes(hashlib.sha256(name.encode()).digest()[:8], signed=True)
    with engine.connect() as connection:
        postgres = engine.dialect.name == "postgresql"
        if postgres and not connection.scalar(
            text("SELECT pg_try_advisory_lock(:key)"), {"key": key}
        ):
            raise RuntimeError("search_lock_unavailable")
        try:
            yield connection
        finally:
            if postgres:
                connection.execute(text("SELECT pg_advisory_unlock(:key)"), {"key": key})
