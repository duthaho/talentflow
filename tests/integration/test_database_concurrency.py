"""Exercise real HTTP routes with more callers than connections and worker tokens."""

import asyncio
import os
from threading import Event, Lock
from unittest.mock import patch
from uuid import uuid4

import anyio.to_thread
import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event

from app.main import create_app
from app.shared.settings import Settings
from tests.integration.test_tenant_rbac import bootstrap_tenant
from tests.postgres import isolated_schema, migrate_schema


@pytest.fixture(scope="module")
def database_url():
    url = os.getenv("CAREERS_TEST_DATABASE_URL")
    if url:
        with isolated_schema(url) as (setup, runtime):
            migrate_schema(setup)
            yield runtime.url
    else:
        yield None


@pytest.mark.parametrize(
    "route,defaults",
    [(route, False) for route in ("listing", "consent", "apply", "staff")]
    + [("listing", True), ("apply", True)],
)
def test_requests_do_not_starve_connection_holders(tmp_path, database_url, route, defaults):
    if database_url is None and route == "apply":
        pytest.skip("Concurrent writes require disposable PostgreSQL, not SQLite's writer lock")
    # Default pools need at least 55 callers to occupy 15 connections, 25
    # checkout workers and 15 queued continuations. Sixty forces that cycle
    # without adding another 60 unrelated serialized audit-chain writes.
    tokens, callers = (40, 60) if defaults else (4, 16)
    engine = create_engine(
        database_url or f"sqlite:///{tmp_path / 'pool.db'}",
        **({} if database_url else {"connect_args": {"check_same_thread": False}}),
        **({} if defaults else {"pool_size": 2, "max_overflow": 0}),
        pool_timeout=10 if defaults else 1,
    )
    settings = Settings(
        app_env="test",
        attachment_storage_root=str(tmp_path / "attachments"),
        rate_limit_enabled=False,
        careers_apply_limit_per_hour=1000,
        careers_apply_limit_per_email_per_day=1000,
    )
    with patch("app.main.build_engine", return_value=engine):
        app = create_app(app_settings=settings)
    errors = []
    exception_handler = app.exception_handlers[Exception]

    async def capture_error(request, error):
        errors.append(
            (type(error).__name__, getattr(getattr(error, "orig", None), "sqlstate", None))
        )
        return await exception_handler(request, error)

    app.add_exception_handler(Exception, capture_error)
    with TestClient(app, raise_server_exceptions=True) as client:
        tenant = bootstrap_tenant(client, "pool-" + uuid4().hex[:16], "admin")
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": "admin"}
        job = client.post(
            "/v1/requisitions", headers=headers, json={"title": "Engineer", "department": "Demo"}
        ).json()
        assert (
            client.patch(
                f"/v1/requisitions/{job['id']}/publication",
                headers=headers,
                json={"published": True},
            ).status_code
            == 200
        )

        async def set_tokens(tokens):
            limiter = anyio.to_thread.current_default_thread_limiter()
            previous = limiter.total_tokens
            limiter.total_tokens = tokens
            return previous

        # Hold the first wave until every worker has attempted a checkout. Unlike
        # sleeps, this forces overlap even when CI schedules requests slowly.
        workers_entered = Event()
        lock = Lock()
        attempts = 0
        connect = engine.pool.connect

        def checkout():
            nonlocal attempts
            with lock:
                attempts += 1
                if attempts >= tokens:
                    workers_entered.set()
            return connect()

        def queried(connection, cursor, statement, parameters, context, executemany):
            if "FROM tenants" in statement or "FROM memberships" in statement:
                assert workers_entered.wait(timeout=5), "Workers did not reach the checkout barrier"

        event.listen(engine, "after_cursor_execute", queried)
        previous = client.portal.call(set_tokens, tokens)
        try:

            async def batch():
                async with httpx.AsyncClient(
                    transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
                    base_url="http://testserver",
                ) as concurrent:

                    async def request(index):
                        if route == "apply":
                            return await concurrent.post(
                                f"/v1/public/tenants/{tenant['slug']}/requisitions/{job['id']}/applications",
                                data={
                                    "first_name": "Test",
                                    "last_name": "Candidate",
                                    "email": f"candidate-{index}@example.test",
                                    "consent_version": "careers-v1",
                                    "consent_accepted": "true",
                                    "website": "",
                                },
                                files={"cv": ("resume.pdf", b"%PDF-1.7\nclean", "application/pdf")},
                            )
                        if route == "staff":
                            return await concurrent.get("/v1/requisitions", headers=headers)
                        suffix = "requisitions" if route == "listing" else "consent"
                        return await concurrent.get(f"/v1/public/tenants/{tenant['slug']}/{suffix}")

                    return await asyncio.gather(*(request(index) for index in range(callers)))

            with patch.object(engine.pool, "connect", checkout):
                responses = client.portal.call(batch)
            assert not errors, errors
            expected = 202 if route == "apply" else 200
            assert [response.status_code for response in responses] == [expected] * callers
            assert engine.pool.checkedout() == 0
        finally:
            client.portal.call(set_tokens, previous)
            event.remove(engine, "after_cursor_execute", queried)
