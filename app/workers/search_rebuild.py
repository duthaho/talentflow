import sys

import app.shared.models  # noqa: F401
from app.modules.search.application.rebuild import RebuildCandidates
from app.modules.search.infrastructure.opensearch import OpenSearchIndex, build_client
from app.modules.search.infrastructure.runtime import advisory_lock, build_search_sessions
from app.modules.search.infrastructure.settings import SearchSettings
from app.modules.search.infrastructure.state import SqlCandidateStateReader


def main():
    settings = SearchSettings()
    sessions = build_search_sessions(settings.database_url)
    engine = sessions.kw["bind"]
    client = build_client(settings)
    try:
        with advisory_lock(engine, "search-rebuild"):
            index = OpenSearchIndex(client)
            if sys.argv[1:] == ["rollback"]:
                previous = index.members("candidates-previous")
                if len(previous) != 1:
                    raise RuntimeError("search_previous_index_unavailable")
                index.swap(previous[0])
            else:
                RebuildCandidates(SqlCandidateStateReader(sessions), index).run()
    finally:
        client.close()
        engine.dispose()


if __name__ == "__main__":
    main()
