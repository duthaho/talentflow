# TalentFlow landing page

The public page at <https://talentflow.duthaho.dev>: concept A, "The Case File" (DUTH-166), built as a static Next.js export
and served by Cloudflare Workers static assets. Spec: [`docs/specs/DUTH-164.md`](../../docs/specs/DUTH-164.md).
Decision record: [ADR 012](../../docs/adr/012-static-marketing-site.md).

The page has no backend, no cookies, no analytics and no third-party requests. The interactive demo runs the stage rules
generated from the real backend command, in memory only.

## Layout

```text
src/app/            layout (metadata), page, 404, robots, sitemap, manifest
src/components/     page sections; client components only where something moves or reacts
src/demo/           demo engine, generated rules.json + rules.golden.json, Demo component (loaded after idle)
src/messages/       every visible string, keyed by ID (en.ts); add vi.ts later without restructuring
src/content/        pattern link manifest with PINNED_COMMIT, captured screen geometry
public/screens/     product screenshots (light/dark, 1x/2x WebP), produced by scripts/capture-screens.mjs
scripts/            post-build CSP + _headers, link check, JS budget, smoke check, capture, icons
test/build/         hygiene tests over out/
e2e/                Playwright specs, run against `wrangler dev`
```

## Local development

Requires Node 22.12+.

```sh
cd apps/landing
npm ci
npm run dev                 # http://localhost:3000, no CSP or _headers
npm run build               # next build → out/, then CSP hashes and out/_headers
npm run preview             # wrangler dev on http://127.0.0.1:8788, production asset engine and headers
```

`LANDING_SITE_URL` (default `https://talentflow.duthaho.dev`) sets the canonical URL, Open Graph URLs, `robots.txt` and
`sitemap.xml` at build time. It is the only configuration value.

## Tests

| Command | What it checks |
| --- | --- |
| `npm run lint` | ESLint, including AC27 bans (storage, network, eval, `dangerouslySetInnerHTML`, inline `style`) |
| `npm run typecheck` | TypeScript strict |
| `npm test` | Vitest: demo engine vs all 162 golden outcomes, copy (AC7/AC8), CSP hashing, capture guard, ESLint bans |
| `npm run test:build-gate` | AC3: `npm run build` runs ESLint first and exits non-zero on a probe that breaks an AC27 rule |
| `npm run build && npm run test:build` | Hygiene of `out/`: no addresses or `mailto:` (C1), no `http://` links (C3), CSP first and every inline script hashed, no inline styles or handlers (AC20/AC20a), no maps, env files, secrets or stray `localhost` (AC24), author info (AC26) |
| `node scripts/js-budget.mjs` | Initial JavaScript before the demo ≤160 KiB gzip (AC16; approved decision below) |
| `npm run check:links` | AC9 offline: `PINNED_COMMIT` is an ancestor of `origin/main` and every linked path exists in it |
| `npm run test:e2e` | Playwright on `wrangler dev`: effective headers per path incl. 404 (AC20b), 404 page (AC6), first screen at 390 px (AC4), metadata (AC5), demo moves and refusals (AC10–AC11a), keyboard (AC12), reset, privacy and CSP violations (AC13/AC19/AC20a), reduced motion and pause (AC18), axe at 390/1440 light/dark (AC17). Firefox and WebKit run the `@smoke` subset |
| `npm run lhci` | Lighthouse CI, mobile, 3 runs, median: every category ≥ 0.95, LCP < 2.5 s, CLS < 0.1, TBT < 200 ms (SEO is not asserted on the 404, which Next marks `noindex`) |

The Python side of the drift guard runs with the main suite. `source_digest` hashes the raw bytes of five files
(`transition_candidate.py`, `candidate_case.py`, `start_date.py`, `candidate_state_machine.py` and
`docs/events/asyncapi.yaml`), so **any** edit to them, even a comment or whitespace, needs `make landing-rules` and a
commit of the regenerated JSON, or `tests/unit/test_landing_demo_rules.py` fails:

```sh
make landing-rules                                   # regenerate src/demo/rules*.json after a backend rule change
uv run python -m pytest tests/unit/test_landing_demo_rules.py tests/unit/test_landing_deploy_config.py
```

### Product screenshots

```sh
(cd ../../web && npm ci)
npm run capture             # needs Playwright's Chromium; writes public/screens/, public/og.png, src/content/screens.json
node scripts/make-icons.mjs # favicon.ico, apple-touch-icon.png, icon-192/512.png from public/favicon.svg
```

The capture renders `web/`'s real components through the harness in `docs/design/DUTH-164/capture/harness/`, with a fake API
holding a fixed set of fictional people (`@example.test` addresses, "Sample Tenant"). `scripts/capture-guard.mjs` refuses to
capture if the tenant, a candidate ID, a candidate name, an address domain or a phone-like number falls outside that set.
Images are re-encoded through a canvas, so they carry no EXIF or XMP (tested). The commit the screens were taken at is in
`src/content/screens.json`.

## Deploy

`.github/workflows/landing.yml` runs on PRs and pushes that touch `apps/landing/**` or the workflow itself:

1. **verify:** `npm ci --ignore-scripts`, zizmor, lint, typecheck, unit tests, build, hygiene, JS budget, link gate,
   `wrangler deploy --dry-run`, then uploads `out/` (kept 30 days).
2. **quality:** downloads that artifact, runs Playwright and Lighthouse CI against `wrangler dev`.
3. **deploy** (push to `main` or `workflow_dispatch` on `main` only): environment `production`, waits for duthaho's approval,
   downloads the tested `out/` (never rebuilds) and runs `npm run deploy -- --message "$GITHUB_SHA"`. Then
   `npm run smoke` checks the live site and reports without failing the job.

PRs never deploy and never see the Cloudflare secrets. The workflow is path-filtered, so it is not a required check; the
drift guard runs in the main Python suite instead.

`wrangler` is an exact-pinned devDependency, always run through `npm run deploy` or `npm exec --no -- wrangler`. Never use
a bare `npx wrangler`, which could fetch an unpinned version. `WRANGLER_SEND_METRICS=false` is set for the whole workflow.

### Secrets and token

Names only; values live in the GitHub environment `production` and nowhere else:

- `CLOUDFLARE_API_TOKEN`: custom token `talentflow-landing-deploy`. Scope: **Account → Workers Scripts: Edit** (duthaho's
  account only) and **Zone → Zone: Read** (`duthaho.dev` only). No IP filter. **Expires 2027-03-01**; rotation reminder
  2027-02-22.
- `CLOUDFLARE_ACCOUNT_ID`.

Both are referenced only in the `env:` of the single deploy step, so `npm ci` and install scripts never see them.

**Rotate the token** (about 5 minutes; also do it at once if it may have leaked):

1. In Cloudflare, create a replacement custom token with the same two permissions and a 90-day expiry.
2. `gh secret set CLOUDFLARE_API_TOKEN --repo duthaho/talentflow --env production` and paste it at the hidden prompt.
   Never put a token in a file, a command argument, the repo or a comment.
3. Re-run the latest successful `Landing` workflow's deploy job (or `workflow_dispatch` on `main`) and confirm it succeeds.
4. Revoke the old token in Cloudflare. Update the expiry date above.

### Residual risk R2 (accepted by duthaho)

`Workers Scripts: Edit` cannot be limited to one script. Anyone holding this token can overwrite **every** Worker in the
account: today that is the six existing Workers (`duthaho-blog`, `duthaho-claudekit`, `duthaho-learninghub`, `poker`,
`stepwise`, `technotes`) as well as `talentflow-landing`, and any Worker created later. The risk is accepted because the
token is reachable only from `main`, every deployment needs duthaho's approval, and it expires after 90 days. Moving
showcase sites to a separate Cloudflare account would close it.

### Repository protection (option a′, DUTH-167)

- **Ruleset on `main`** (active, no bypass): changes only through a pull request, 0 required approvals (every PR is opened
  by the `duthaho` account, so a required approval could never be given), force pushes and deletion blocked, no required
  status checks. `.github/CODEOWNERS` names duthaho for the workflows, `wrangler.jsonc` and the landing `package*.json`; the
  ruleset does not enforce Code Owner review, so the file documents ownership rather than gating.
- **Environment `production`:** deployment branches "Selected: `main`", required reviewer `duthaho`, "Prevent self-review"
  off (deploys run as duthaho), no admin bypass. This approval is the real gate: a modified `landing.yml` on `main` cannot
  read the token until someone approves the deployment.
- Accepted residual risk: agents use duthaho's GitHub token and could technically approve a deployment through the API.
  Convention forbids it; a separate identity is a follow-up on DUTH-43.

### Zone `duthaho.dev`: deviation from AC23a (accepted by duthaho)

duthaho chose to change nothing on the zone. There is no Configuration Rule and no Redirect Rule for this hostname. The
state recorded on 2026-12-01 (owner-reported):

| Setting | Value | How the page copes |
| --- | --- | --- |
| Email Address Obfuscation | on | No address or `mailto:` in any HTML page (C1, build-blocking test) |
| Automatic HTTPS Rewrites | on | No `http://` URL in `href`/`src` (C3, build-blocking test) |
| Server-side Excludes | on | The page has no `<!--sse-->` blocks |
| Always Use HTTPS | off | HSTS (one year) from the first HTTPS response; a first visit typed as `http://` is served over HTTP |
| SSL mode | full | Not relevant: the origin is a Worker |
| Rocket Loader, Speed Brain, Web Analytics, Zaraz | off / none | — |
| Bot Fight Mode | unknown | `no-transform` on every HTML and 404 response (C2) stops script injection; a challenge would only affect the smoke check |
| HSTS at zone level | disabled | The Worker sends its own header, without `preload` |

Because edge features can be switched on later (R4), the post-deploy smoke check (C4) compares the `sha256` of `/` and of
a 404 response with `out/`, looks for `/cdn-cgi/` and `cloudflareinsights` in the body, checks for a `Speculation-Rules`
header and re-checks every response header. Any difference becomes a `::warning::` annotation and a row in the job
summary; it never fails the job.

### Rollback

`wrangler rollback` to the previous version, run by duthaho with personal credentials (the CI token is not widened for it),
or re-run the deploy job of an earlier successful run within the 30-day artifact retention. To take the site down, detach
the custom domain or delete the Worker; Cloudflare removes the DNS record it created.

## Acceptance decisions (2026-12-01)

duthaho resolved the four pending QA items on DUTH-168; the spec's Plan approval decisions records the source comment.

- **JavaScript budget (AC16):** approved at **160 KiB gzip (163,840 bytes)**, replacing 100 KB. The existing
  `scripts/js-budget.mjs` gate matches this budget; the tested home/404 measure 149.2/142.1 KiB.
- **404 SEO (AC15):** approved exception for the correctly `noindex` 404 page. Performance, Accessibility and Best
  Practices remain gated on both pages; SEO remains gated on the home page.
- **Manual accessibility (AC17):** duthaho accepted the missing VoiceOver/NVDA and real 200% browser-zoom passes for
  this delivery. These checks were **not performed**. Existing keyboard, sampled 320 px reflow and axe results do not
  replace a real screen-reader pass or establish that the waived checks pass.
- **Source access:** the repository is now public; source, pinned pattern and quick-start links can be visited without
  signing in. The post-deploy smoke check still reports each link.
