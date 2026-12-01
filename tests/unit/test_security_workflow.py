"""CodeQL needs workflow metadata access when uploading SARIF in a private repo."""

from pathlib import Path

import yaml


def test_codeql_upload_permissions_are_complete_and_job_scoped() -> None:
    workflow = yaml.safe_load(Path(".github/workflows/security.yml").read_text())
    existing_permissions = {"contents": "read", "security-events": "write"}
    assert workflow["permissions"] == existing_permissions
    codeql = workflow["jobs"]["codeql"]
    # Job-level permissions replace the workflow map; retain checkout and SARIF access.
    assert codeql.get("permissions") == {**existing_permissions, "actions": "read"}
    for name, job in workflow["jobs"].items():
        if name != "codeql":
            assert "actions" not in job.get("permissions", workflow["permissions"])
