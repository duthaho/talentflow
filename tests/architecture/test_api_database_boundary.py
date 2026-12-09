"""API import closure must never include worker-only credentials or entrypoints."""

import ast
from importlib.util import resolve_name
from pathlib import Path

from app.shared.settings import Settings


def test_api_cannot_import_or_read_bypass_credentials():
    modules = {".".join(p.with_suffix("").parts): p for p in Path("app").rglob("*.py")}
    pending = [
        "app.main",
        *(
            m
            for m in modules
            if m.startswith("app.api.") or (m.startswith("app.modules.") and ".api." in m)
        ),
    ]
    visited = set()
    while pending:
        module = pending.pop()
        if module in visited or module not in modules:
            continue
        visited.add(module)
        assert module != "app.shared.worker_settings"
        source = modules[module].read_text()
        assert "WORKER_DATABASE_URL" not in source
        assert "MIGRATION_DATABASE_URL" not in source
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.ImportFrom):
                target = node.module or ""
                if node.level:
                    target = resolve_name("." * node.level + target, module.rsplit(".", 1)[0])
                pending.append(target)
                pending.extend(f"{target}.{name.name}" for name in node.names)
            elif isinstance(node, ast.Import):
                pending.extend(name.name for name in node.names)
    assert not {"worker_database_url", "migration_database_url"} & Settings.model_fields.keys()


def test_each_worker_entrypoint_declares_its_registered_engine_purpose():
    from app.shared.database import DatabaseWorker

    entrypoints = {
        "app/modules/notifications/application/run_outbox_publisher.py": "OUTBOX_RELAY",
        "app/modules/notifications/application/run_email_worker.py": "NOTIFICATION",
        "app/workers/webhooks.py": "WEBHOOK",
        "app/workers/onboarding.py": "ONBOARDING",
        "app/workers/retention.py": "RETENTION",
        "app/workers/pii_backfill.py": "PII_BACKFILL",
        "app/workers/pii_rewrap.py": "PII_REWRAP",
        "app/workers/audit_verify.py": "AUDIT_VERIFY",
        "app/workers/webhook_secret_rewrap.py": "WEBHOOK_SECRET_REWRAP",
    }
    assert set(entrypoints.values()) == set(DatabaseWorker.__members__)
    for path, purpose in entrypoints.items():
        tree = ast.parse(Path(path).read_text())
        calls = [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in {"build_engine", "build_session_factory"}
        ]
        assert len(calls) == 1, path
        keywords = {kw.arg: ast.unparse(kw.value) for kw in calls[0].keywords}
        assert keywords["role"] == "DatabaseRole.WORKER", path
        assert keywords["worker"] == f"DatabaseWorker.{purpose}", path
