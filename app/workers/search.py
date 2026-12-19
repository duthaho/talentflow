"""Continuous single-projector process; `rebuild` delegates to the rebuild command."""

import sys

from sqlalchemy import text

import app.shared.models  # noqa: F401
from app.modules.search.application.project import ProjectCandidate
from app.modules.search.application.rebuild import RebuildCandidates
from app.modules.search.infrastructure.consumer import SearchConsumer
from app.modules.search.infrastructure.opensearch import OpenSearchIndex, build_client
from app.modules.search.infrastructure.replay import replay_dead_letters
from app.modules.search.infrastructure.runtime import advisory_lock, build_search_sessions
from app.modules.search.infrastructure.settings import SearchSettings
from app.modules.search.infrastructure.state import SqlCandidateStateReader
from app.shared.observability import configure_logging, configure_telemetry
from app.shared.rabbitmq import RabbitBroker
from app.shared.worker_runtime import WorkerLoop


def main():
    if sys.argv[1:] == ["replay"]:
        settings = SearchSettings()
        broker = RabbitBroker(
            settings.rabbitmq_url.get_secret_value(),
            consumer="search",
            bindings=("candidate_case.*.v1", "interview.*.v1", "offer.*.v1"),
        )
        try:
            print(f"Replayed {replay_dead_letters(broker)} search dead letters")
        finally:
            broker.close()
        return
    if sys.argv[1:] in (["rebuild"], ["rollback"]):
        from app.workers.search_rebuild import main as rebuild

        return rebuild()
    if sys.argv[1:]:
        raise SystemExit("usage: python -m app.workers.search [rebuild|rollback|replay]")
    settings = SearchSettings()
    configure_logging()
    configure_telemetry(settings)
    sessions = build_search_sessions(settings.database_url)
    engine = sessions.kw["bind"]
    client = build_client(settings)
    index = OpenSearchIndex(client)
    reader = SqlCandidateStateReader(sessions)
    # Catalog bindings include types this projection does not use; ack as ignored.
    broker = RabbitBroker(
        settings.rabbitmq_url.get_secret_value(),
        consumer="search",
        bindings=("candidate_case.*.v1", "interview.*.v1", "offer.*.v1"),
    )
    consumer = SearchConsumer(broker, ProjectCandidate(reader, index))

    def ready():
        broker.connect()
        health = client.cluster.health(wait_for_status="yellow", timeout="5s", request_timeout=5)
        if health.get("timed_out"):
            raise RuntimeError("search_cluster_not_ready")
        if not index.members("candidates"):
            with advisory_lock(engine, "search-rebuild"):
                RebuildCandidates(reader, index).run()

    try:
        with advisory_lock(engine, "search-projector") as lock_connection:

            def cycle():
                # Losing the lock connection must stop this projector rather than
                # let another process project concurrently after a DB restart.
                try:
                    lock_connection.execute(text("SELECT 1"))
                except Exception:
                    loop.request_stop()
                    raise RuntimeError("search_projector_lock_lost") from None
                return consumer.drain(should_stop=loop.stopping)

            loop = WorkerLoop(
                name="search",
                cycle=cycle,
                readiness_check=ready,
                poll_seconds=settings.worker_poll_seconds,
                max_backoff_seconds=settings.worker_max_backoff_seconds,
                grace_seconds=settings.worker_shutdown_grace_seconds,
                probe_port=settings.search_probe_port,
            )
            loop.run()
    finally:
        broker.close()
        client.close()
        engine.dispose()


if __name__ == "__main__":
    main()
