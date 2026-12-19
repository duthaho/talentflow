"""Existing workflow tests explicitly run with both capabilities on, offline.

Flag behavior tests supply their own file or RPC settings. No production bypass.
"""

import os
from pathlib import Path

import pytest


def pytest_collection_finish(session):
    if os.environ.get("PII_OPENBAO_STRICT") == "1" and not session.items:
        raise pytest.UsageError("pii-openbao must collect tests")


def pytest_sessionfinish(session, exitstatus):
    if os.environ.get("PII_OPENBAO_STRICT") == "1" or os.environ.get("DUTH66_TEST_STRICT") == "1":
        reporter = session.config.pluginmanager.get_plugin("terminalreporter")
        if reporter.stats.get("skipped"):
            session.exitstatus = pytest.ExitCode.TESTS_FAILED


os.environ["FEATURE_FLAGS_PROVIDER"] = "file"
os.environ["KEY_SERVICE_BACKEND"] = "memory"
os.environ["FLAGD_OFFLINE_FLAG_SOURCE_PATH"] = str(Path(__file__).parent / "fixtures/flags-on.json")


@pytest.fixture
def feature_flags():
    from app.modules.feature_flags.infrastructure.openfeature import OpenFeatureFlags
    from app.shared.settings import Settings

    adapter = OpenFeatureFlags(Settings())
    try:
        yield adapter
    finally:
        adapter.close()
