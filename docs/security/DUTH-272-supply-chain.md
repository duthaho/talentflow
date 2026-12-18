# DUTH-272 supply-chain evidence

Checked 2026-12-18. Python client: `opensearch-py==3.2.0` (Apache-2.0),
needed for the supported OpenSearch transport, bulk writes and scroll helpers.
The lock file pins its transitive dependencies.

`uvx --python 3.13 pip-audit --disable-pip --no-deps -r <(uv export --no-dev --no-hashes --no-emit-project)`
reported **no known vulnerabilities** for the resolved runtime Python dependencies.

Trivy **0.77.0**, database updated on the check date:

```sh
trivy image --timeout 15m --scanners vuln --severity HIGH,CRITICAL \
  --format json --output opensearch-trivy.json opensearchproject/opensearch:3.10.1
```

Scanned platform: **arm64**. Image repository digest:
`sha256:e4376b22e50c281676aba06a35eefcb28c6481d956ac751c71f2a4551eb4a108`.
This is evidence for that image/platform/database, not an amd64 scan or a future tag.

Result: **8 High findings, 0 Critical**, across three CVEs:

| CVE | Bundled dependency / locations | Findings |
|---|---|---|
| CVE-2026-102554 | Guava 32.1.3-jre (ML, security analytics), 33.0.0-jre (security's bundled OpenSAML), 33.2.1-jre (gRPC transport, performance analyzer), 33.5.0-jre (anomaly detection) | 6 High |
| CVE-2026-77422 | JLine builtins 3.21.0 (ML) | 1 High |
| CVE-2026-77423 | JLine builtins 3.21.0 (ML) | 1 High |

The scanner lists patched Guava 33.7.2 and JLine 3.30.15 / 4.3.1. Replacing jars
inside upstream plugins is not a verified OpenSearch distribution upgrade and
has not been attempted. Disabling the local security plugin does not remove its
bundled vulnerable dependency from the image. No suppression or risk acceptance
is implied by the local-only configuration.

**Release blocker:** duthaho must authorize risk acceptance, or the team must
select and verify an approved patched image before release. The implementation
must remain blocked pending that decision; functional test success is separate
from this unresolved supply-chain risk. Full scanner JSON accompanies the issue
handoff as an attachment.

Primary advisories: [Guava GHSA-xxph-c9ww-hj94](https://github.com/google/guava/security/advisories/GHSA-xxph-c9ww-hj94),
[JLine GHSA-r2xf-8xr9-62gw](https://github.com/jline/jline3/security/advisories/GHSA-r2xf-8xr9-62gw),
[JLine GHSA-2v9w-34q6-wpqx](https://github.com/jline/jline3/security/advisories/GHSA-2v9w-34q6-wpqx).
