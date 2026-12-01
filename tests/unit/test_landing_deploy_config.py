"""AC23 / C5: the landing deploy chain keeps the Cloudflare token out of reach of untrusted code."""

import json
import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github/workflows/landing.yml"
LANDING = ROOT / "apps/landing"
SECRETS = ("CLOUDFLARE_API_TOKEN", "CLOUDFLARE_ACCOUNT_ID")


def _workflow() -> dict:
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))


def _steps(workflow: dict):
    for job_name, job in workflow["jobs"].items():
        for step in job["steps"]:
            yield job_name, step


def test_actions_are_pinned_to_full_shas():
    for _, step in _steps(_workflow()):
        if "uses" in step:
            assert re.fullmatch(r"[\w.-]+/[\w.-]+@[0-9a-f]{40}", step["uses"]), step["uses"]


def test_permissions_and_triggers_are_minimal():
    workflow = _workflow()
    triggers = workflow[True]
    assert workflow["permissions"] == {}
    assert "pull_request_target" not in triggers and "workflow_run" not in triggers
    for job in workflow["jobs"].values():
        assert job["permissions"] == {"contents": "read"}


def test_only_the_deploy_job_uses_production_and_only_on_main():
    jobs = _workflow()["jobs"]
    with_env = [name for name, job in jobs.items() if "environment" in job]
    assert with_env == ["deploy"]
    assert jobs["deploy"]["environment"]["name"] == "production"
    assert "refs/heads/main" in jobs["deploy"]["if"]
    assert jobs["deploy"]["needs"] == "quality" and jobs["quality"]["needs"] == "verify"


def test_secrets_appear_only_in_the_deploy_step_env():
    workflow = _workflow()
    for name, job in workflow["jobs"].items():
        assert not any(s in json.dumps(job.get("env", {})) for s in SECRETS), name
    holders = [
        (job, step.get("name"))
        for job, step in _steps(workflow)
        if any(s in json.dumps(step) for s in SECRETS)
    ]
    assert holders == [("deploy", "Deploy the tested artifact")]
    step = next(s for j, s in _steps(workflow) if s.get("name") == "Deploy the tested artifact")
    assert set(step["env"]) == set(SECRETS)
    assert step["run"] == 'npm run deploy -- --message "$GITHUB_SHA"'
    assert not any(s in json.dumps(workflow.get("env", {})) for s in SECRETS)


def test_run_steps_are_safe():
    workflow = _workflow()
    assert workflow["env"]["WRANGLER_SEND_METRICS"] == "false"
    for _, step in _steps(workflow):
        run = step.get("run", "")
        assert not re.search(r"(^|\s)npx\s", run), run
        assert "set -x" not in run and "WRANGLER_LOG" not in run and "whoami" not in run
        assert "${{" not in run, run
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"]["persist-credentials"] is False
        if step.get("uses", "").startswith("actions/upload-artifact@"):
            assert ".wrangler" not in step["with"]["path"]


def test_wrangler_config_has_no_second_origin():
    text = re.sub(
        r"^\s*//.*$", "", (LANDING / "wrangler.jsonc").read_text(encoding="utf-8"), flags=re.M
    )
    config = json.loads(text)
    assert config["workers_dev"] is False
    assert config["preview_urls"] is False
    assert "main" not in config
    assert config["routes"] == [{"pattern": "talentflow.duthaho.dev", "custom_domain": True}]
    assert config["assets"] == {
        "directory": "./out",
        "not_found_handling": "404-page",
        "html_handling": "auto-trailing-slash",
    }


def test_wrangler_is_exact_pinned_and_run_through_npm():
    package = json.loads((LANDING / "package.json").read_text(encoding="utf-8"))
    assert re.fullmatch(r"\d+\.\d+\.\d+", package["devDependencies"]["wrangler"])
    assert package["scripts"]["deploy"] == "wrangler deploy"


def test_dependabot_and_codeowners_cover_the_deploy_chain():
    dependabot = yaml.safe_load((ROOT / ".github/dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = {(u["package-ecosystem"], u["directory"]) for u in dependabot["updates"]}
    assert {("github-actions", "/"), ("npm", "/apps/landing")} <= ecosystems
    owners = (ROOT / ".github/CODEOWNERS").read_text(encoding="utf-8")
    for path in (
        "/.github/workflows/",
        "/apps/landing/wrangler.jsonc",
        "/apps/landing/package.json",
        "/apps/landing/package-lock.json",
    ):
        assert re.search(rf"^{re.escape(path)}\s+@duthaho$", owners, flags=re.M), path
