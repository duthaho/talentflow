import logging
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from app.shared.database import (
    DatabaseRole,
    DatabaseWorker,
    build_engine,
    build_session_factory,
    check_app_role,
)
from app.shared.observability import JsonFormatter
from app.shared.settings import Settings
from app.shared.worker_settings import WorkerSettings


@pytest.mark.parametrize("worker", list(DatabaseWorker))
def test_registered_worker_logs_once_without_credentials(worker, caplog):
    caplog.set_level(logging.INFO)
    sessions = build_session_factory(
        "postgresql+psycopg://talentflow_worker:private-password@localhost/example",
        role=DatabaseRole.WORKER,
        worker=worker,
    )
    engine = sessions.kw["bind"]
    try:
        records = [r for r in caplog.records if r.message == "db.bypass_engine_opened"]
        assert len(records) == 1
        record = records[0]
        assert record.role == "talentflow_worker"
        assert record.worker == worker.value
        assert record.application_name == f"talentflow-{worker.value}"
        rendered = JsonFormatter().format(record)
        assert '"role": "talentflow_worker"' in rendered
        assert '"application_name":' in rendered
        assert "private-password" not in caplog.text + rendered
        assert "postgresql" not in caplog.text + rendered
    finally:
        engine.dispose()


def test_unregistered_roles_and_unlabelled_worker_engines_are_rejected():
    with pytest.raises(ValueError, match="DatabaseRole"):
        build_engine("sqlite://", role="talentflow_worker")
    with pytest.raises(ValueError, match="registered worker"):
        build_engine("sqlite://", role=DatabaseRole.WORKER)
    with pytest.raises(ValueError, match="Only worker"):
        build_engine("sqlite://", worker=DatabaseWorker.AUDIT_VERIFY)
    with pytest.raises(TypeError):
        build_session_factory("sqlite://")


@pytest.mark.parametrize("superuser,bypass", [(True, True), (False, True), (False, False)])
def test_api_role_startup_guard(superuser, bypass, caplog):
    engine = MagicMock()
    engine.dialect.name = "postgresql"
    engine.connect.return_value.__enter__.return_value.execute.return_value.one.return_value = (
        superuser,
        bypass,
    )
    if superuser:
        with pytest.raises(RuntimeError, match="superuser"):
            check_app_role(engine)
    else:
        check_app_role(engine)
        assert ("db.app_role_bypasses_rls" in caplog.text) == bypass
        from app.shared.observability import app_role_bypasses_rls

        assert list(app_role_bypasses_rls.collect())[0].samples[0].value == int(bypass)
    check_app_role(SimpleNamespace(dialect=SimpleNamespace(name="sqlite")))


def production(cls=Settings, **overrides):
    values = dict(
        app_env="production",
        key_service_backend="openbao",
        auth_mode="oidc_jwt",
        database_url="postgresql+psycopg://talentflow_app:random-local-only@db/talentflow",
        cors_allowed_origins="https://console.example.test",
        oidc_issuer="https://issuer.example.test",
        oidc_audience="talentflow-api",
        oidc_jwks_url="https://issuer.example.test/jwks",
        redis_url="redis://db/0",
        attachment_scan_mode="clamav",
        attachment_storage_root="/var/lib/talentflow",
        calendar_public_base_url="https://api.example.test",
        webhook_secret_keys="primary:S0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0s=",
        webhook_secret_active_key_id="primary",
    )
    values.update(overrides)
    return cls(_env_file=None, **values)


@pytest.mark.parametrize("user", ["postgres", "talentflow_worker", "talentflow_migrator"])
def test_production_rejects_non_app_user(user):
    with pytest.raises(ValidationError, match="user talentflow_app"):
        production(database_url=f"postgresql+psycopg://{user}:random-local-only@db/talentflow")


@pytest.mark.parametrize(
    "password", ["", "dev-app-password", "placeholder", "changeme", "password", "talentflow"]
)
def test_production_rejects_placeholder_database_passwords(password):
    with pytest.raises(ValidationError, match="placeholder database"):
        production(database_url=f"postgresql+psycopg://talentflow_app:{password}@db/talentflow")


def test_worker_settings_read_only_worker_url_and_reject_shared_app_url(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", "postgresql://talentflow_app:app-secret@db/example")
    monkeypatch.setenv(
        "WORKER_DATABASE_URL", "postgresql://talentflow_worker:worker-secret@db/example"
    )
    assert make_url(WorkerSettings(_env_file=None).database_url).username == "talentflow_worker"
    assert "worker-secret" not in repr(WorkerSettings(_env_file=None))
    with pytest.raises(ValidationError, match="user talentflow_worker"):
        production(
            WorkerSettings,
            WORKER_DATABASE_URL="postgresql+psycopg://talentflow_app:random-local-only@db/talentflow",
        )
    assert production().database_role == "talentflow_app"
    assert (
        production(
            WorkerSettings,
            WORKER_DATABASE_URL="postgresql+psycopg://talentflow_worker:random-local-only@db/talentflow",
        ).database_role
        == "talentflow_worker"
    )


def test_api_lifespan_rejects_superuser_before_schema_or_feature_flags(monkeypatch):
    from fastapi.testclient import TestClient

    import app.main as main

    engine = MagicMock()
    engine.dialect.name = "postgresql"
    engine.connect.return_value.__enter__.return_value.execute.return_value.one.return_value = (
        True,
        True,
    )
    monkeypatch.setattr(main, "build_engine", lambda _: engine)
    create_all = MagicMock()
    monkeypatch.setattr(main.Base.metadata, "create_all", create_all)
    app = main.create_app(app_settings=Settings(database_url="sqlite://"))
    with pytest.raises(RuntimeError, match="superuser"), TestClient(app):
        pass
    create_all.assert_not_called()
    engine.dispose.assert_called_once()


@pytest.mark.parametrize(
    "module,worker",
    [
        ("app.workers.audit_verify", DatabaseWorker.AUDIT_VERIFY),
        ("app.workers.webhook_secret_rewrap", DatabaseWorker.WEBHOOK_SECRET_REWRAP),
    ],
)
def test_maintenance_cli_emits_structured_bypass_event(module, worker, tmp_path):
    import json
    import os
    import subprocess
    import sys

    import app.shared.models  # noqa: F401
    from app.shared.database import Base

    url = f"sqlite:///{tmp_path / 'maintenance.db'}"
    engine = build_engine(url)
    Base.metadata.create_all(engine)
    engine.dispose()
    result = subprocess.run(
        [sys.executable, "-m", module],
        env={**os.environ, "WORKER_DATABASE_URL": url},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    records = [json.loads(line) for line in result.stderr.splitlines() if line.startswith("{")]
    events = [record for record in records if record.get("event") == "db.bypass_engine_opened"]
    assert len(events) == 1
    assert events[0]["worker"] == worker.value
    assert events[0]["role"] == "talentflow_worker"
    assert events[0]["application_name"] == f"talentflow-{worker.value}"
    assert url not in result.stderr
