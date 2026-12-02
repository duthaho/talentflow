# GitHub Actions dependencies

All external `uses:` references are pinned to full commit SHAs with a `# vX.Y.Z`
comment. Pins retain the versions behind the existing major tags; this change
does not upgrade action majors. Resolve a version tag through the upstream
repository's Git refs API, dereferencing annotated tags to a **commit**, before
editing a pin. Do not copy a SHA from an unrelated repository or blog.

Dependabot checks the `github-actions` ecosystem weekly and groups action
updates into reviewable PRs. Review the upstream release and SHA/version comment
together, and run the workflow security check before merging. Preserve this
entry when adding other ecosystems to `.github/dependabot.yml`.

CI's `workflow-security` job runs the same zizmor version as the landing
workflow (`1.33.1`) against the whole `.github/workflows` directory. It includes
`ci.yml`, `security.yml`, `infrastructure.yml`, and `landing.yml` once the landing
PR lands, as well as future workflows. Medium and higher findings fail the job.
Run the same check locally:

```sh
pipx run zizmor==1.33.1 --min-severity medium .github/workflows
```

Checkouts use `persist-credentials: false`: no job pushes code, and build
artifacts must not retain checkout credentials. Only CodeQL receives
`security-events: write` (and `actions: read` for private-repo SARIF upload).
Trivy jobs inherit only `contents: read`. The permission regression test verifies
both CodeQL's required access and the absence of SARIF write access elsewhere.

No new secrets or environment variables are required. Revert the change's commit
to roll back the pins, lint job and updater configuration; no deployed resources
or application data are affected.
