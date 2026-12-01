# ADR 012: Static marketing site on Cloudflare Workers static assets

Status: accepted under the approved DUTH-164 plan.
Date: 2026-12-01.
Issue: DUTH-164 (plan), DUTH-168 (implementation).

## Context

TalentFlow had no public surface. The landing page (`apps/landing`) has to explain the product in one screen, let a visitor
use the real stage rules without a backend, and meet measurable performance, accessibility and security bars. The repository
runs locally only (DUTH-43); nothing else is hosted.

## Decision

- **A separate static Next.js app.** `apps/landing` is its own npm package (own `package-lock.json`, not a workspace), on the
  same Next major as `web/` with `output: "export"`, `trailingSlash: true`, unoptimised images and no source maps. `web/`,
  its lockfile and its Docker context are untouched.
- **Hosting:** Cloudflare Workers static assets at `https://talentflow.duthaho.dev`. `wrangler.jsonc` has no `main`, so no
  code runs per request; `not_found_handling: "404-page"` serves `404.html` with status 404; `workers_dev` and
  `preview_urls` are off, so the custom domain is the only origin.
- **Security headers are split.** Each page carries a meta CSP whose `script-src` lists only `sha256-` hashes, computed
  after `next build` from the exported HTML (`scripts/postbuild.mjs`). Directives a meta tag cannot carry, and headers that
  do not touch scripts, are sent from `out/_headers`, generated in the same step. Every path gets
  `Cache-Control: public, max-age=0, must-revalidate, no-transform` except `/_next/static/*`, which drops it with
  `! Cache-Control` and gets a one-year immutable value. `no-transform` also stops edge features from rewriting the HTML.
- **Drift guard (option C).** `scripts/landing_demo_rules.py` runs the real `TransitionCandidateHandler.handle` with in-memory
  ports over all 162 (from, to, approved offer) cases and writes `rules.json` and `rules.golden.json`.
  `tests/unit/test_landing_demo_rules.py` fails when they are stale, and the landing Vitest suite fails unless the TS engine
  reproduces every golden outcome. A guard-order change in the backend therefore fails CI.
- **Product screens are captured, not drawn.** `scripts/capture-screens.mjs` renders `web/`'s real components through the
  DUTH-164 capture harness with a fixed fictional data set, refuses any other tenant or candidate, and re-encodes through a
  canvas so no metadata survives.
- **CI/CD** is `.github/workflows/landing.yml`: `verify` (lint, types, unit tests, build, hygiene, budget, link gate,
  `wrangler deploy --dry-run`) → `quality` (Playwright with axe, header and privacy checks on `wrangler dev`, Lighthouse CI)
  → `deploy` (environment `production`, `main` only, tested artifact, secrets in that one step's `env:`), followed by a
  smoke check that reports and never gates.

## Rejected options

- **GitHub Pages** (first choice): no response headers, so no `frame-ancestors`, HSTS or cache control.
- **Cloudflare Workers Builds (Git integration):** deploys on push without waiting for the GitHub gates.
- **Cloudflare Pages:** Workers static assets is Cloudflare's current path for new static sites, with the same `_headers` and
  404 semantics.
- **`cloudflare/wrangler-action`:** a third-party action inside the job that holds the token. An exact-pinned `wrangler`
  devDependency run through `npm run deploy` is enough.
- **A route in `web/`:** `web/` is a BFF behind Keycloak; mixing a public static page into it widens its attack surface.
- **S3 + CloudFront, Astro or 11ty:** more infrastructure, or a second frontend stack to maintain.
- **A rules module shared with `web/`:** would break `web/`'s build context. **Parsing the backend source with regexes:**
  cannot see guard order.

## Consequences

- A Cloudflare API token lives in CI (custom token: Workers Scripts Edit on one account, Zone Read on `duthaho.dev`,
  90-day expiry). `Workers Scripts: Edit` cannot be scoped to one script, so it covers every Worker in the account
  (residual risk R2, accepted by duthaho). Rotation is in `apps/landing/README.md`.
- Asset behaviour is tied to `compatibility_date`; bump it deliberately and rerun the `wrangler dev` header tests.
- No PR preview deployments. Revisit with a preview-only token or a separate account.
- CSP hashes change every build, so the hashing step and its tests are part of the build, not a one-off.
- A second Node lockfile, and Next upgrades in lockstep with `web/`.
- Manual Cloudflare setup. duthaho chose to change nothing on the `duthaho.dev` zone, so the page itself must stay free of
  anything edge features would rewrite (no addresses, no `http://` links); the build tests and the smoke check enforce that.
- The framework floor of Next 16 + React 19 is about 140 KB of gzip JavaScript, above the spec's 100 KB budget; see the
  open decision in `apps/landing/README.md`.

## Revisit when

- The repository gets a licence or becomes public: the page copy and the AC9 link check change with it.
- Cloudflare offers per-script token scopes, or the site moves to its own account (closes R2).
- A Next release lowers the framework bundle enough to meet the 100 KB budget, or the page drops React.
