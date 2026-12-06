"""Rewrap encrypted webhook keys; retain old KEKs until this completes."""

import app.shared.models  # noqa: F401
from app.modules.webhooks.infrastructure.cipher import build_cipher
from app.modules.webhooks.infrastructure.maintenance import rewrap_batch
from app.shared.database import DatabaseRole, DatabaseWorker, build_session_factory
from app.shared.observability import configure_logging
from app.shared.worker_settings import settings


def main():
    configure_logging()
    sessions = build_session_factory(
        settings.database_url, role=DatabaseRole.WORKER, worker=DatabaseWorker.WEBHOOK_SECRET_REWRAP
    )
    try:
        with sessions() as session:
            while rewrap_batch(
                session, build_cipher(settings), settings.retention_worker_batch_size
            ):
                pass
    finally:
        sessions.kw["bind"].dispose()


if __name__ == "__main__":
    main()
