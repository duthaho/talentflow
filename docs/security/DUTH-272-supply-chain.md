# DUTH-272 supply-chain evidence

**Current decision (2026-12-19):** duthaho accepted the three remaining CVEs for
OpenSearch 3.10.1 **only in local/CI**, with review on **2027-03-19** and immediate
upgrade when upstream provides an image with zero High/Critical findings. See
[ADR 018: time-bounded risk acceptance](../adr/018-candidate-search-projection.md#time-bounded-risk-acceptance-for-local-and-ci)
for the owner, dates, full image digest, required PII canary/RLS controls and
upgrade conditions. The eight High findings remain open and visible below.

Initial check: 2026-12-18. Python client: `opensearch-py==3.2.0` (Apache-2.0),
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

The following scans are historical evidence, not a clean vulnerability result.
Full scanner JSON accompanies the issue handoff as attachments; the current
local/CI risk decision is documented in ADR 018 above.

Primary advisories: [Guava GHSA-xxph-c9ww-hj94](https://github.com/google/guava/security/advisories/GHSA-xxph-c9ww-hj94),
[JLine GHSA-r2xf-8xr9-62gw](https://github.com/jline/jline3/security/advisories/GHSA-r2xf-8xr9-62gw),
[JLine GHSA-2v9w-34q6-wpqx](https://github.com/jline/jline3/security/advisories/GHSA-2v9w-34q6-wpqx).

## Patched-image follow-up (2026-12-19)

duthaho selected a patched image on DUTH-276; Phương-CTO handed that decision to
DUTH-272. At that stage no risk acceptance had been granted. A replacement must have **zero High and
zero Critical findings**, be pinned by digest, then pass acceptance and CI before
PR #98 leaves draft.

The newest published stable versions in the maintained release lines were checked:
[2.19.9](https://github.com/opensearch-project/OpenSearch/releases/tag/2.19.9)
(2026-12-16) and [3.10.1](https://github.com/opensearch-project/OpenSearch/releases/tag/3.10.1)
(2026-11-24). The distribution build repository also reports 3.10.1 as its latest
release. Registry inspection shows that `latest` still resolves to 3.10.1's
unchanged digest.

| Candidate | Resolved repository/index digest | arm64 scan result |
|---|---|---|
| `opensearchproject/opensearch:3.10.1` / `latest` | `sha256:e4376b22e50c281676aba06a35eefcb28c6481d956ac751c71f2a4551eb4a108` | **8 High, 0 Critical**, 3 distinct CVEs |
| `opensearchproject/opensearch:2.19.9` | `sha256:a18d1ba5245830372a50c159074e35caefbd9bf8300a3183815a5b6bae181b43` | **10 High, 2 Critical**, 9 distinct CVEs |

Platform manifests: 3.10.1 arm64 is
`sha256:97bc5ff0d065db5fe152880ec0543d4202985a5aac96cd29bcaf646894b42bc1`;
2.19.9 arm64 is
`sha256:c6d7d004c6c86a61d6bbe6bb39d66239b776813581fb3a5908b5bfb864d59453`.
These are arm64 findings, not an amd64 clearance or a claim about every historical
or third-party image.

Trivy 0.77.0 completed both scans with `--exit-code 1`. The vulnerability DB
metadata is `UpdatedAt=2026-12-18T07:06:25Z`,
`NextUpdate=2026-12-19T07:06:25Z`; Java DB is
`UpdatedAt=2026-12-18T01:05:16Z`, `NextUpdate=2026-12-21T01:05:16Z`.
`trivy image --download-db-only` completed before scanning; both databases were
within their published validity windows at the check time (approximately 02:41 UTC).
Scans ran sequentially against the available databases. The final scans explicitly
used `--ignorefile /dev/null`, bypassing the repository's pre-existing certifi
exception; both reports contain zero suppressed findings:

```sh
trivy image --timeout 15m --skip-db-update --skip-java-db-update \
  --ignorefile /dev/null --scanners vuln --severity HIGH,CRITICAL --exit-code 1 \
  --format json --output opensearch-2.19.9-trivy.json \
  opensearchproject/opensearch:2.19.9
# Same arguments for 3.10.1; report: opensearch-3.10.1-recheck-trivy.json
```

3.10.1 retains the eight findings listed in the initial check. Remaining 2.19.9
findings are:

| CVE | Severity | Dependency | Findings |
|---|---|---|---|
| CVE-2025-14813 | Critical | Bouncy Castle 1.79 | 1 |
| CVE-2026-8763 | Critical | Bouncy Castle 1.79 | 1 |
| CVE-2026-13506 | High | Bouncy Castle 1.79 | 1 |
| CVE-2026-5598 | High | Bouncy Castle 1.79 | 1 |
| CVE-2026-10050 | High | Jetty security 9.4.58.v20250814 | 1 |
| CVE-2026-102554 | High | Guava 32.1.3-jre / 33.2.1-jre / 33.4.0-jre | 4 |
| CVE-2026-108106 | High | snappy-java 1.1.10.7 | 1 |
| CVE-2026-93451 | High | snappy-java 1.1.10.7 | 1 |
| CVE-2026-150246 | High | shadow-utils 2:4.9-12.amzn2023.0.4 | 1 |

**Historical outcome:** neither latest stable candidate passed the scan, so the
issue was blocked. duthaho subsequently accepted the 3.10.1 risks for local/CI
under the conditions recorded in ADR 018. Compose now pins that accepted image
by the full digest above; CI acceptance and hiring-e2e inherit the same pin.
Replacement-image acceptance and `search-integration` must run when a qualifying
patched candidate is available. No vulnerability findings are suppressed by this
decision.
