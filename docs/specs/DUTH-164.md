# DUTH-164: Marketing landing page for TalentFlow

## Context and problem

TalentFlow has a full hiring flow, an event-driven backend and a pattern catalog in the README. None of it is visible to someone who has not cloned the repo and run `docker compose up`. duthaho wants a public landing page that explains what TalentFlow is within a few seconds and makes it worth trying. It should meet a "$10k agency build" bar for design, copy, motion, performance and accessibility, and it must not read as a generic SaaS template (request on DUTH-163, 2026-11-30).

State of `main` at `79c656b`:

- The only frontend is `web/` (Next.js 16, React 19, Tailwind 4, shadcn/ui; ADR-004). Its `/` route is the authenticated pipeline board, and every page except `/careers/<slug>` needs Keycloak and the API.
- The candidate lifecycle is the explicit state machine in `app/modules/workflow/domain/candidate_state_machine.py` (9 stages, 3 terminal). Integration events are catalogued in `docs/events/asyncapi.yaml` (ADR-006), e.g. `candidate_case.stage_changed.v1`.
- The README pattern catalog lists 21 implemented patterns, each with code, tests and ADR links.
- Runtime is local-only (DUTH-43 decision 1). Nothing is publicly hosted today.
- At that revision, the repo had no `LICENSE` file and its public code was not open source, unlike the supporting stack (Postgres, Keycloak, RabbitMQ, etc.). DUTH-187 subsequently adopts [Apache-2.0](../../LICENSE); DUTH-194 tracks the corresponding landing-page wording update.

## Decisions from the requester (duthaho, on this issue, 2026-11-30)

1. **Hosting:** static build deployed to **Cloudflare Workers (static assets)** at **`https://talentflow.duthaho.dev`**. The `duthaho.dev` zone is already on duthaho's Cloudflare account. No backend. *(Revised by duthaho on 2026-11-30 at the plan step; this replaces the original GitHub Pages answer.)*
2. **Placement:** a separate app at `apps/landing/` in the monorepo. `web/` is not touched.
3. **Primary CTA:** "Try the demo", an interactive demo that runs on the landing page itself, uses only sample data, and needs no backend. Secondary CTA: view the source on GitHub.
4. **Language:** English first. Strings are structured so Vietnamese can be added later without restructuring.
5. **Visuals:** real TalentFlow UI captured from seed data (no real PII), recomposed in the page's own layout. No stock illustration.
6. **Analytics:** none in v1. No cookies, no third-party requests.
7. **Brand:** none defined yet. The chosen concept proposes a wordmark, palette and type. Public author info is allowed.
8. **Sequencing:** the landing page is the focus. It stays in stage 6 of DUTH-43, and stage 7 waits.

## Goals

- A visitor understands within one screen what TalentFlow is: a multi-tenant hiring workflow platform, built as an enterprise-architecture showcase you can run locally.
- The visitor can *use* the product on the page. They move a sample candidate through the real lifecycle and see the enterprise machinery each action triggers (rule check, version bump, audit entry, domain event), without signing up or running anything.
- A technical visitor can go from the page to proof: the pattern catalog links each claim to its code, tests and ADR on GitHub.
- The design direction is chosen from documented research and at least 2 distinct concepts, not from a template.
- Measurable quality: Lighthouse, Core Web Vitals and WCAG 2.2 AA targets are enforced in CI, not just checked once by hand.

## Non-goals

- Changes to `web/`, the API or any backend module. The demo never calls the API.
- A Vietnamese translation (only the i18n-ready structure ships).
- Analytics, cookies, consent banners, newsletter sign-up, contact or "book a demo" forms, or any collection of visitor data.
- Any Worker code. The deploy is static assets only, so there is no `main` script and nothing runs per request.
- PR preview deployments. Previews would need the Cloudflare token in jobs that run PR code (see Plan → Threat model).
- Blog, docs site, pricing, changelog or multiple marketing pages. One landing page plus a 404.
- Choosing a licence for the repo (see Risks: claims must match the current licence).
- Moving `web/` under `apps/`.

## Users and use cases

| Visitor | Comes from | What they need from the page |
|---|---|---|
| Engineering lead / CTO evaluating the work | GitHub, LinkedIn, CV link | In under a minute: what it is, that it is real, and how it is built. Proof links to code. |
| Recruiter or hiring manager (non-technical) | Shared link | A clear one-line story, a product they can click through, and who built it. |
| Developer who wants to run it | GitHub README, search | The `docker compose up` path, prerequisites, and a link to the quick start. |
| Keyboard, screen-reader or reduced-motion user | Any of the above | The same content and the same demo, fully operable without a mouse and without motion. |

## The page

### Narrative (copy outline, final wording in the plan)

1. **Hero:** a one-sentence positioning line, a supporting line, the primary CTA "Try the demo" (scrolls or focuses to the demo) and the secondary CTA "View the source". No carousel, no rotating words. The LCP element is the headline text, not an image.
2. **The demo:** see the next section. It sits directly under the hero, partly visible above the fold on desktop.
3. **Under the hood:** a curated subset (6–8) of the README pattern catalog. Each item has a one-line "why it matters" and links to code, tests and ADR on GitHub at a pinned commit.
4. **Real product:** 2–4 captured screens of `web/` from seed data (board, candidate detail with audit timeline, offer approval inbox, reports), composed with the concept's own art direction.
5. **Run it yourself:** the quick-start command with a copy button, prerequisites, and a link to `README.md#quick-start`.
6. **Built by:** the author's name and GitHub profile, a link to the repo, and the stack list (with "open-source stack", never "open-source product"; see Constraints).
7. **Footer:** repo link, licence status as stated in the repo, and "No cookies, no tracking".

### Interactive demo (primary CTA)

A client-only sandbox that renders a small pipeline from bundled sample data (one tenant, one requisition, 5–8 fictional candidates whose names come from a fixed seed list).

- The visitor moves a candidate between stages with a pointer (drag or click) **and** with the keyboard (focus a card, choose a target stage from an accessible menu). Drag is never the only way.
- Every move is checked against the rules of the **generic stage command** `PATCH /v1/candidate-cases/{candidate_case_id}/stage` (`TransitionCandidate.handle` in `app/modules/candidates/application/transition_candidate.py`), which is stricter than the state machine alone. A refused move shows the message the API returns as the `422` `detail` for that rule. Showing the rule is the point. The rules, in the order the API applies them:
  1. **Offer-flow guard (DUTH-105):** any target in `offer_pending_approval`, `offer_approved` or `offer_rejected` is refused with "Offer stages can only be changed through the offers flow". The board still shows those columns, like `web/` does.
  2. **Approved-offer guard:** `offer_approved → hired` needs an approved offer. Each sample candidate carries an `approved_offer` flag. The seeded `offer_approved` candidate has one, so hiring them is allowed, and the demo says the offer was approved through the offers flow.
  3. **State machine:** the target must be in `_ALLOWED_TRANSITIONS` (`app/modules/workflow/domain/candidate_state_machine.py`), e.g. `applied → hired` is refused.
- The effective move set is therefore the same as `GENERIC_STAGE_TRANSITIONS` in `web/src/lib/pipeline/stages.ts`. `start_date` is not modelled. The demo never sends it, which the API accepts.
- Each accepted move shows, beside the board, what TalentFlow does on the server: the version increment (optimistic locking), the audit entry, and the `candidate_case.stage_changed.v1` event envelope as it would be written to the outbox. Field names follow `docs/events/asyncapi.yaml`.
- A "Reset demo" control restores the initial data. State lives in memory only: no `localStorage`, no cookies, no network.
- A persistent label says the data is fictional sample data.
- The demo bundle loads after the hero is interactive (deferred import or on near-viewport), so it does not count against LCP.
- Out of scope for the demo: interviews, offers, approvals, auth and multi-tenancy switching. The "Real product" section shows those as screenshots.

**Drift guard:** `rules.json` is *generated* by running the real `TransitionCandidateHandler.handle` (see Plan → Design), not hand-mirrored. A pytest in the Python suite fails when the committed file differs from a fresh generation, and a Vitest test proves the TS engine reproduces the generated outcome matrix. A backend change that makes the demo untruthful, including a change in guard order, fails CI. `web/` keeps its existing mirror unchanged.

## Contract

There is no API contract: the landing page calls nothing. The only contract is the demo rules file `apps/landing/src/demo/rules.json`, guarded by the drift test:

```json
{
  "source_digest": "<sha256 of the backend source files the file was generated from>",
  "stages": ["applied", "screening", "interviewing", "offer_pending_approval", "offer_approved", "offer_rejected", "hired", "rejected", "withdrawn"],
  "allowed_transitions": { "applied": ["screening", "rejected", "withdrawn"], "...": [] },
  "offer_flow_stages": ["offer_pending_approval", "offer_approved", "offer_rejected"],
  "messages": {
    "offer_flow": "Offer stages can only be changed through the offers flow",
    "approved_offer_required": "An approved offer is required before hiring a candidate",
    "invalid_transition": "Invalid candidate stage transition: {from} -> {to}"
  },
  "stage_changed_fields": ["candidate_case_id", "from_stage", "to_stage", "version"]
}
```

The envelope the demo shows is the CloudEvents 1.0 structured envelope of ADR-006 (the envelope schema in `docs/events/asyncapi.yaml`, whose required attributes start with `specversion`, `id`, `source`, `type`), filled with fictional IDs. The drift test also checks that the demo renders every required envelope attribute.

## Competitive research

### Method

The stage-1 sub-issue delivers a research board in `docs/design/DUTH-164/research.md`: screenshots, captured on a stated date, of the current homepages of at least 8 HR/ATS products (Greenhouse, Lever, Ashby, Workable, Teamtailor, SmartRecruiters, Recruitee, BambooHR) and 4 developer-tool or infra sites known for distinctive design. Each one is annotated with its hero structure, CTA, proof device, type, motion and what it does well. This spec records the recurring category patterns the board must confirm or correct. Desk search on 2026-11-30 found mostly vendor-authored comparisons and template galleries, not independent teardowns, so first-hand capture is required ([SaaSFrame ATS gallery](https://www.saasframe.io/landing-page-examples/recruiting-applicant-tracking-systems), [UX Planet: 250 SaaS landing pages](https://uxplanet.org/i-reviewed-250-saas-landing-pages-avoid-these-10-common-design-mistakes-a1a8499e6ee8)).

### Patterns to avoid (the "template tells")

| Pattern | Why it reads as generic | What we do instead |
|---|---|---|
| Headline that fits any competitor ("Hire the best talent, faster") | Interchangeable; says nothing about this product | A claim only TalentFlow can make: real workflow, real architecture, runnable locally |
| "Book a demo" as the only door | Gated; asks for commitment before value | The demo *is* the page; no form |
| Product screenshot tilted in a browser or device frame, floating on a gradient blob | The most copied hero composition in SaaS | Live, interactive UI, or real screens in editorial composition |
| Purple/blue mesh gradient, glassmorphism cards | Default AI/SaaS aesthetic since 2023 | Concept-specific palette with a reason |
| Logo wall and "Trusted by 10,000+ teams" | We have no customers; faking it would be dishonest | Proof is code: links to tests, ADRs and CI |
| Three-column icon + title + blurb feature grid; generic bento grid | Says "features" without showing any | Patterns shown with consequences (illegal move refused, event emitted) |
| Stock photos of smiling people at laptops; 3D blob illustrations | Decoration with no information | Real product UI and diagrams of real flows |
| Testimonial carousel, G2 badges, pricing table | Not applicable to a showcase | Omitted |
| Scroll-jacking, heavy parallax, autoplay video | Hurts performance, accessibility and control | Motion that explains state changes and honours `prefers-reduced-motion` |
| Several equal CTAs in the hero | Decision paralysis | One primary, one quiet secondary |

## Design concepts

The plan step delivers both concepts as clickable HTML prototypes of the hero plus the demo section, at mobile (390 px) and desktop (1440 px) widths, with screenshots attached to the issue. duthaho picks one, or a stated mix, before implementation. Each concept defines its wordmark, palette (checked for AA contrast), type pairing (self-hosted, subset, at most 2 families), grid, motion language and copy voice.

### Concept A: "The Case File"

The page is an editorial dossier on one fictional candidate's journey, set like a well-designed print document.

- **Type:** a high-contrast serif for display, with a monospace for system facts (versions, event types, timestamps).
- **Palette:** warm paper off-white, ink black, and one stamp colour (vermilion) for state changes. A dark variant follows the system preference.
- **Layout:** asymmetric editorial grid with wide margins and margin notes. Each section is a "page" of the file. The demo is the open case file: stages as tabbed dividers, the audit trail as a typed log in the margin.
- **Motion:** a stamp or press effect when a stage changes, and ink-in text reveals on scroll. All of it is replaced by instant state changes under reduced motion.
- **Voice:** precise, documentary, slightly dry.
- **Risk:** serif-led editorial can feel "magazine" rather than "software". It must still look like a product within one screen.

### Concept B: "Signal Path"

The page is a live systems schematic. A hire is a signal travelling through the architecture.

- **Type:** a neo-grotesk for display and text, with a monospace for labels.
- **Palette:** a dark graphite field, with one signal colour (phosphor green or amber, chosen for contrast) for active paths and neutral greys for idle ones. A light variant is supported.
- **Layout:** a strict modular grid that reads as an engineering drawing (hairline rules, coordinates, numbered callouts). The demo board sits on the left. On the right, a schematic lights up the path each move takes: command → state machine → DB + audit (one transaction) → outbox → RabbitMQ → webhook / notification consumers.
- **Motion:** SVG path draws that follow the actual event flow, ending on the event envelope. Under reduced motion, the end state shows with a static highlight.
- **Voice:** confident, technical, short sentences.
- **Risk:** dark technical schematics are popular with developer-tool sites. Distinctness comes from the schematic being driven by real domain events, not decoration, and the research board must confirm it does not resemble a specific site.

Concepts must not copy the layout, illustrations or copy of any specific existing site. The research board is the reference for what to avoid, not a mood board to reproduce.

## Acceptance criteria

Research and design (verified in the stage-1 sub-issue, before stage 2 starts):

- AC1: Given the stage-1 deliverable, when duthaho reviews it, then `docs/design/DUTH-164/research.md` holds dated annotations and URLs for ≥ 8 HR/ATS and ≥ 4 other homepages and a confirmed "patterns to avoid" list, and the captures themselves are attached to the stage-1 issue (third-party screenshots are not committed to the public repo).
- AC2: Given the stage-1 deliverable, when duthaho reviews it, then both concepts exist as HTML prototypes of hero + demo at 390 px and 1440 px, with screenshots attached to the issue, and duthaho's choice is recorded on the issue before implementation starts.

Page and content:

- AC3: Given `apps/landing`, when `npm run build` runs, then it produces a fully static export (no server runtime, no API routes), and the build fails on TypeScript or ESLint errors.
- AC4: Given the deployed page at 390 px, when it first renders, then the headline, one-line positioning, "Try the demo" and "View the source" are visible without scrolling.
- AC5: Given the page, when inspected, then it has `lang="en"`, a unique `<title>` and meta description, a canonical URL, Open Graph and Twitter card tags with a 1200×630 image, `robots.txt`, `sitemap.xml`, a favicon set (SVG, ICO and apple-touch) and a web manifest.
- AC6: Given an unknown path under the site, when requested on `talentflow.duthaho.dev`, then the custom `404.html` is served with HTTP status 404 (`assets.not_found_handling: "404-page"`), styled in the concept, with a link home.
- AC7: Given every visible string, when the source is inspected, then it comes from one English messages module keyed by ID, and no component holds hard-coded copy.
- AC8: Given the page copy, when reviewed, then it never calls TalentFlow itself "open source", and it states no customer counts, logos, testimonials or other unverifiable claims.
- AC9: Given the "Under the hood" items, when each link is followed, then it points at a path that exists in the repo at a pinned commit that is an ancestor of `main`. All links come from one manifest plus a `PINNED_COMMIT` constant; the CI gate checks them offline with `git merge-base --is-ancestor` and `git cat-file -e`. A post-deploy HTTP check reports, but does not gate.

Interactive demo:

- AC10: Given the demo, when a visitor moves a candidate along an allowed transition, then the card moves, the version increments, an audit entry appears, and a `candidate_case.stage_changed.v1` envelope with the correct `from_stage`, `to_stage` and `version` is shown.
- AC11: Given the demo, when a visitor attempts a move the generic stage command refuses, then the move is refused, the card stays, and the API's reason for that rule is shown and announced to assistive technology. At least these cases are tested: `applied → hired` and `hired → withdrawn` (state machine; `hired → offer_*` gets the offer-flow message because that guard runs first); `interviewing → offer_pending_approval` and `offer_pending_approval → offer_approved` (offer-flow guard).
- AC11a: Given the seeded `offer_approved` candidate with an approved offer, when the visitor moves them to `hired`, then the move is accepted. Given a sample candidate in `offer_approved` with `approved_offer: false` (unit test only), then the move is refused with the approved-offer message.
- AC12: Given only a keyboard, when a visitor uses the demo, then every action available by pointer (select a card, move it, reset) is reachable and operable with a visible focus indicator, and no action depends on drag.
- AC13: Given the whole page and the 404 in use (scroll everything, use the demo, reset), when network and storage are inspected, then after load there are zero requests, and cookies, `localStorage`, `sessionStorage`, IndexedDB and Cache Storage stay empty with no service worker registered. Reset restores the initial data.
- AC14: Given a change in the outcome of `TransitionCandidateHandler.handle` for any (from, to, approved_offer) case (transition table, guard set, guard order or message), or in the required fields of `CandidateCaseStageChangedData` or the event envelope, when the Python suite runs, then `tests/unit/test_landing_demo_rules.py` fails until `make landing-rules` regenerates `rules.json` and `rules.golden.json`; and the landing Vitest suite fails unless the TS engine reproduces all 162 golden outcomes.

Quality bars (enforced in CI on the production build):

- AC15: Given Lighthouse CI on mobile emulation (3 runs, median), when it runs on the home page and the 404, then Performance, Accessibility and Best Practices are each ≥ 95 on both pages, and SEO is ≥ 95 on the home page. The 404 is exempt from the SEO threshold because it correctly carries `noindex` (duthaho approval, 2026-12-01).
- AC16: Given the same runs, then LCP < 2.5 s, CLS < 0.1 and TBT < 200 ms (lab proxy for INP < 200 ms), and the initial JavaScript before the demo loads is ≤ 160 KiB gzip (163,840 bytes; duthaho approval, 2026-12-01).
- AC17: Given axe-core in Playwright on the home page (with the demo open) and the 404, at 390 px and 1440 px, when it runs, then it reports zero violations of WCAG 2.2 A/AA rules. Keyboard and 320 px reflow evidence is recorded in the QA comment. duthaho waived the missing VoiceOver/NVDA and real 200 % browser-zoom passes on 2026-12-01; these checks remain unperformed, not passed.
- AC18: Given `prefers-reduced-motion: reduce`, when the page is used, then no transform, scroll-linked or path-draw animation runs, and every state change is still communicated (Playwright test with emulated media).
- AC19: Given the deployed page, when its requests are inspected, then every request goes to the site's own origin (fonts and images self-hosted, no third-party scripts), and no cookies are set.
- AC20: Given the built HTML, when inspected, then every page carries a meta Content-Security-Policy with `default-src 'self'`, `script-src 'self'` plus `sha256-` hashes only, **no `'unsafe-inline'` and no `'unsafe-eval'` in `script-src`**, `connect-src 'self'`, `object-src 'none'`, `base-uri 'self'` and `form-action 'none'`. Next's inline scripts change per build, so the hashes are computed by a post-build step from the exported HTML, and a test fails the build if any inline script lacks a matching hash. Directives a meta tag cannot carry are sent as response headers instead (AC20b). The CSP also sets `img-src 'self' data:`, `font-src 'self'`, `style-src 'self'`, `frame-src 'none'`, `worker-src 'none'` and `manifest-src 'self'`, plus `<meta name="referrer" content="strict-origin-when-cross-origin">`. Components use no inline `style` attributes; dynamic values go through classes or CSS variables set via CSSOM. A framework-emitted inline style that cannot be avoided is documented in the PR and decided at `security_review`.
- AC20b: Given `out/_headers` and the asset engine, when the **effective** response headers are computed for `/`, `/index.html`, one `/_next/static/...` file, `/favicon.svg` and one unknown path (404), using Cloudflare's merge rules (all matching rules apply, and values of the same header are joined unless removed with `! Header`), then:
  - every response carries a header CSP limited to directives that do not touch scripts (`frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'none'`), `Strict-Transport-Security: max-age=31536000; includeSubDomains` (no `preload`, and no zone-level HSTS for `duthaho.dev`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: accelerometer=(), autoplay=(), camera=(), display-capture=(), encrypted-media=(), fullscreen=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), midi=(), payment=(), picture-in-picture=(), publickey-credentials-get=(), screen-wake-lock=(), usb=(), xr-spatial-tracking=()` (only features Chromium recognises; an unknown feature logs a console error that costs Lighthouse Best Practices), and `Cross-Origin-Opener-Policy: same-origin`;
  - `Cache-Control` has exactly one value per path: `public, max-age=31536000, immutable` for `/_next/static/*` (the rule removes the inherited value with `! Cache-Control`), and `public, max-age=0, must-revalidate, no-transform` for everything else, including HTML and the 404 (`no-transform` also stops Cloudflare JavaScript Detections from injecting);
  - `GET /_headers` returns 404.

  The headers come from `out/_headers`, generated after the CSP-hash step. The build test runs against `wrangler dev`, not against the file text. The post-deploy smoke check repeats it against the live URL, including the 404 response, and reports without gating.
- AC20a: Given every exported page including `404.html`, when inspected, then the CSP meta is the first element of `<head>` after `<meta charset>`, no `on*=` attribute or `javascript:` URL exists, and a Playwright run over the production build records zero `securitypolicyviolation` events across scroll, demo use, reset and the 404.

Delivery:

- AC21: Given a push to `main` that touches the landing inputs, when `landing.yml` runs, then it builds, tests and deploys the tested `out/` artifact (kept 30 days) to the Cloudflare Worker `talentflow-landing` with `npm run deploy -- --message "$GITHUB_SHA"`, and the site serves that commit at `https://talentflow.duthaho.dev`. PRs run build, lint, unit tests, `wrangler deploy --dry-run`, Lighthouse CI and axe; they never deploy and never see Cloudflare secrets.
- AC22: Given the repo docs, when read, then ADR-012 records the static-site and hosting decision, `apps/landing/README.md` covers local dev, build, tests and deploy, and the root README links the live page.

Security (from the threat model at `plan`):

- AC23: Given `.github/workflows/landing.yml` and `apps/landing`, when checked in the PR job (`zizmor` or `actionlint`, plus config tests), then:
  - every `uses:` is pinned to a 40-char SHA, top-level `permissions: {}`, jobs have only `contents: read`, and there is no `pull_request_target` or `workflow_run`;
  - only the deploy job references the environment `production` (deployment branches: `main` only, no admin bypass), which holds `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID` as **environment** secrets;
  - the secrets are set only in the **step-level** `env:` of the deploy step, never at job level, so `npm ci` and install scripts cannot see them;
  - `wrangler` is an exact-pinned devDependency installed by `npm ci` and run via `npm run deploy` / `npm exec --no -- wrangler`. A bare `npx wrangler` is forbidden (it could fetch an unpinned version).
  - `WRANGLER_SEND_METRICS=false`; no `set -x`, no `WRANGLER_LOG=debug`, no `wrangler whoami`; `.wrangler/` and `~/.config/.wrangler/` are never uploaded;
  - `wrangler.jsonc` has `"workers_dev": false` and `"preview_urls": false`, so `*.workers.dev` and version preview URLs do not exist;
  - checkout uses `persist-credentials: false`, no user-controlled `${{ github.event.* }}` is interpolated into `run:`, and `.github/dependabot.yml` covers `github-actions` and npm in `apps/landing`;
  - `.github/CODEOWNERS` assigns duthaho to `.github/workflows/**`, `apps/landing/wrangler.jsonc` and `apps/landing/package*.json`. Together with the `main` ruleset, or the required reviewer on `production` (Rollout, step 1), this means no unreviewed change reaches the token.
- AC23a: Given the Cloudflare zone `duthaho.dev`, when the page is served, then no Cloudflare feature injects or rewrites content for `talentflow.duthaho.dev`. A Configuration Rule on `http.host eq "talentflow.duthaho.dev"` turns off Rocket Loader, Email Address Obfuscation, Server-side Excludes, Automatic HTTPS Rewrites and Zaraz. Web Analytics auto-injection, Bot Fight Mode (whose JavaScript Detections cannot be turned off separately) and Speed Brain are off. No Worker route, Snippet or Transform Rule matches this hostname. The post-deploy smoke check reports: the body `sha256` of `/` and of a 404 path equals the file in `out/`; the body contains no `/cdn-cgi/` or `cloudflareinsights`; there is no `Speculation-Rules` header. `qa` repeats it together with the AC13/AC19/AC20a runtime checks on the live URL.
- AC24: Given the build output `out/`, when the hygiene test runs, then it contains no `*.map` or `.env*` files, only allow-listed `NEXT_PUBLIC_*` values, a clean secret scan, and `localhost`/`127.0.0.1`/`:8000` only in the allow-listed quick-start text.
- AC25: Given the product screenshots and OG image, when produced, then a Playwright capture script generated them from a freshly seeded stack with a fixed list of fictional candidates (RFC 2606 or `.local` emails, no phone numbers), it refuses to run against any other tenant or candidate set, metadata is stripped (tested), the capture commit is recorded in the PR, and `security_review` checks every image.
- AC26: Given the source and `out/`, when scanned, then author info is limited to the name and GitHub profile URL, with no email, phone or hotlinked photo (test, with an allow-list for `*@talentflow.local` in screenshot alt text).
- AC27: Given `apps/landing/src`, when ESLint runs, then `dangerouslySetInnerHTML` and the storage, network and eval APIs (`localStorage`, `sessionStorage`, `document.cookie`, `indexedDB`, `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `navigator.sendBeacon`, `navigator.serviceWorker`, `eval`, `Function`) are errors.

## Reviews at plan

| Who | When | What they deliver |
|---|---|---|
| Đông-SA | `plan` | Confirms `apps/landing` placement and the static-export/Cloudflare Workers architecture. Decides the drift-guard design (one shared rules module for `web/` and `apps/landing`, or two guarded mirrors) and records it in the landing ADR. |
| Hoàng-Security | `plan`, then `security_review` on the implementation PR | Threat model for the first publicly hosted surface: the Cloudflare deploy workflow (API token scope and storage, actions pinned by SHA, secrets only in the deploy job), the response headers, the meta CSP and its hash generation (AC20), the no-third-party/no-storage guarantee (AC13, AC19), screenshot PII (seed data only) and public author info. **The implementation PR goes through `security_review`; no `skip-security`.** |
| Diễm-QA | `plan`, then `qa` | Test plan for AC10–AC18: demo rule cases, keyboard and screen-reader passes, reduced motion, Lighthouse and axe in CI. Runs and records the manual a11y pass (AC17) in `qa`. |
| Hiếu-FE | `plan` (prototypes), then `in_progress` | Builds the two concept prototypes (AC2), then implements the chosen concept. |
| Trung-PM | `code_review` | Code review, including design review against the "patterns to avoid" table. |

## Constraints

- **Stack:** Next.js (same major as `web/`) with `output: "export"`, TypeScript strict, Tailwind 4. No shadcn dependency is required. Components are bespoke to the concept. Any animation library must be justified against the JS budget. CSS and WAAPI come first.
- **Cloudflare Workers static assets:** the site is served at the root of `https://talentflow.duthaho.dev`, so there is no `basePath`. `apps/landing/wrangler.jsonc`:
  ```jsonc
  {
    "name": "talentflow-landing",
    "compatibility_date": "<date at implementation>",
    "assets": { "directory": "./out", "not_found_handling": "404-page", "html_handling": "auto-trailing-slash" },
    "routes": [{ "pattern": "talentflow.duthaho.dev", "custom_domain": true }],
    "workers_dev": false,
    "preview_urls": false
  }
  ```
  With no `main` it is an assets-only Worker, so no code runs per request. Cloudflare creates the DNS record and certificate for the custom domain. Response headers come from `out/_headers`.
- **Deploy workflow:** a separate workflow (`.github/workflows/landing.yml`). Only its deploy job gets the Cloudflare secrets, through a `production` environment limited to `main`. Actions are pinned by SHA, and the workflow is path-filtered to `apps/landing/**` and the drift-test inputs.
- **Secrets (names only):** `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`, stored as environment secrets of the GitHub environment `production`, never in the repo, `wrangler.jsonc` or logs. The token is a **custom** token (not the "Edit Cloudflare Workers" template, which also grants KV, R2, Tail, Account Settings and Routes). Its scope is **Account → Workers Scripts: Edit** (duthaho's account only) and **Zone → Zone: Read** (`duthaho.dev` only), expiry 90 days, no IP filter (GitHub-hosted runner ranges are too wide to help). No `Workers Routes: Edit` and no `DNS: Edit`. If the first deploy fails on auth at the domain step, add only the permission the error names. If it succeeds without `Zone: Read`, drop it. The final scope and the rotation procedure (new token → update secret → re-run deploy → revoke old) are recorded in `apps/landing/README.md`.
- **Honesty of claims:** no "open source" for the product while the repo has no OSI licence. Screenshots come from seed data with fictional names only. Pattern claims must link to existing code.
- **Privacy:** no analytics, cookies, third-party fonts or embeds. The author's public info is limited to what duthaho approved as public (name and GitHub profile).
- **Accessibility:** WCAG 2.2 AA including 2.4.11 Focus Not Obscured, 2.5.7 Dragging Movements (single-pointer alternative) and 2.5.8 Target Size (≥ 24×24 CSS px).
- **Repo conventions:** existing lint, test and coverage gates for Python and `web/` keep passing. The new app gets its own `lint`, `typecheck`, `test`, `build` scripts and CI job.

## Risks

- **"$10k" is subjective.** It is mitigated by making it two-part: measurable bars (AC15–AC20) plus duthaho choosing from prototypes before build (AC2). Design review against the "patterns to avoid" table happens at code review.
- **The demo becomes a second product.** Scope is capped at stage moves on one board. Interviews and offers are shown only as screenshots.
- **The demo misrepresents the backend.** This is mitigated by the drift test (AC14) and by labelling the demo as a simulation of the server's behaviour.
- **Licence ambiguity.** Visitors may assume they can reuse the code. The page states the licence status exactly as in the repo. Choosing a licence is a separate decision for duthaho (follow-up, not blocking).
- **Performance vs. motion.** Rich motion can push TBT and LCP over budget. Motion is CSS/WAAPI-first, the demo loads after the hero, and the budgets fail the PR.
- **Cloudflare setup needs human steps.** duthaho creates the API token, stores the two secrets, and confirms the zone settings in AC23a. Until then, the deploy job fails while PR checks still pass.
- **A Cloudflare token in CI is a new secret class for this repo.** It is a minimal custom token with a 90-day expiry, held in a `main`-only environment, set only on the deploy step, and used after all gates. `Workers Scripts: Edit` cannot be limited to one script, so it covers every Worker in the account (accepted residual R2, see Threat model).
- **`main` has no branch protection today** (`gh api repos/duthaho/talentflow/branches/main/protection` → not protected). Without it, anyone with write access could push a modified `landing.yml` straight to `main` and use the token. Setup step 1 closes this before the secrets exist.
- **Screenshot staleness.** Captured UI drifts as `web/` evolves. A script captures them from the seeded stack (Playwright) so they can be regenerated, and the commit they were taken at is recorded.

## Open questions

None open. All 8 scoping questions were answered by duthaho on 2026-11-30. The concept choice (AC2) is a planned decision in the stage-1 sub-issue, not an open scope question.

## Rollout and rollback

- **Rollout:** PRs build and test only. The first push to `main` with `landing.yml` deploys once duthaho has finished the setup checklist below. The root README links `https://talentflow.duthaho.dev` once it is live.
- **Domain:** `talentflow.duthaho.dev` is attached as a Workers custom domain, so Cloudflare manages its DNS record and certificate. Detaching the custom domain or deleting the Worker removes the record. Do not leave a dangling manual CNAME.
- **Human setup checklist (duthaho, before the secrets are created and before the first deploy):**
  1. **Protect `main`** (decision for duthaho; pick one): (a) a ruleset on `main` that requires a PR with ≥ 1 approval and Code Owner review, blocks force-push and deletion, and allows no bypass, plus the `CODEOWNERS` file from AC23; or (b) **Required reviewers: duthaho** on the `production` environment, so every deploy needs one approval click.
  2. Turn on 2FA for the Cloudflare account.
  3. Create the custom API token with the scope in Constraints, expiring in 90 days.
  4. Create the GitHub environment `production`: deployment branches "Selected: `main`", no admin bypass, holding `CLOUDFLARE_API_TOKEN` and `CLOUDFLARE_ACCOUNT_ID`.
  5. In zone `duthaho.dev`, add the Configuration Rule for `talentflow.duthaho.dev` and turn off Web Analytics auto-injection, Bot Fight Mode and Speed Brain (AC23a). Set SSL to Full (strict) and turn on Always Use HTTPS. Check that no route, Snippet or Transform Rule matches the hostname.
  6. Confirm no DNS record exists for `talentflow.duthaho.dev`.
- **Rollback:** `wrangler rollback` to the previous Worker version, run by duthaho with personal credentials (the CI token is not widened for this), or re-run the deploy job of an earlier successful workflow run within the 30-day artifact retention. That redeploys the run's SHA; `workflow_dispatch` always builds the current head of `main`. To take the site down, detach the custom domain or delete the Worker; no DNS record is left dangling. The app is isolated in `apps/landing` with no runtime coupling, so reverting its PR has no effect on `web/` or the API.

## Plan

Inputs on this issue (thread `01a22a1b`, 2026-11-30): technical design by Đông-SA, threat model by Hoàng-Security, test plan by Diễm-QA. This section consolidates them. Where they differed, the decision is stated.

### Design summary (Đông-SA)

- **App:** `apps/landing` is a standalone npm package with its own `package-lock.json`, not an npm workspace, so `web/`'s lockfile and Docker build context stay untouched. It uses Next `16.4.6` (same as `web/`), Node 22, `output: "export"`, `trailingSlash: true`, `images.unoptimized`, `poweredByHeader: false`. It is not added to `docker-compose.yml`.
- **One config value:** `LANDING_SITE_URL` (default `https://talentflow.duthaho.dev`) drives canonical, OG, `sitemap.xml` and `robots.txt`. The site is at the domain root, so there is no `basePath`/`assetPrefix`. `404.html` sits at the artifact root and is served by `not_found_handling: "404-page"`. A post-build step writes `out/_headers` (AC20b).
- **CI:** a new `.github/workflows/landing.yml`, leaving `ci.yml` unchanged:
  - `verify` (PR and push): `npm ci`, lint, typecheck, Vitest, build, post-build CSP hashing and its test, `_headers` generation, `npm run deploy -- --dry-run --outdir .wrangler-dry` (validates `wrangler.jsonc` without secrets), offline link check, then upload `out/` (`retention-days: 30`).
  - `quality` (needs `verify`): serves `out/` with **`wrangler dev`** (`npm run preview` = `wrangler dev --ip 127.0.0.1 --port 8788`, `WRANGLER_SEND_METRICS=false`, no login), which runs Cloudflare's own asset engine locally, so `_headers` merging, `html_handling` and `404-page` behave as in production. It then runs Playwright with axe, reduced motion, privacy, CSP and effective-header checks (AC20b), then Lighthouse CI (`@lhci/cli` devDependency, `upload.target: filesystem`). A hand-written static server is a fallback only if workerd proves unstable on the runner.
  - `deploy` (needs `quality`, push to `main` or `workflow_dispatch` on `main` only): `environment: production`, `concurrency: { group: landing-deploy, cancel-in-progress: false }`. Steps: checkout (`persist-credentials: false`) → `setup-node` → `npm ci` (try `--ignore-scripts`) → download the tested `out/` → `npm run deploy -- --message "$GITHUB_SHA"` with the two secrets in that step's `env:` only. It never rebuilds. It is followed by the post-deploy smoke check (AC20b, AC23a, AC6, same-origin), which reports without gating.
  - The workflow is path-filtered and is **not** a required check (a skipped required check hangs as pending). The drift guard therefore runs in the Python suite, which runs on every PR.
- **Drift guard (option C, decided):** `scripts/landing_demo_rules.py` (`make landing-rules`) runs the real `TransitionCandidateHandler.handle` with in-memory fakes for its four ports over all 9×9×{approved_offer} = 162 cases. It writes `apps/landing/src/demo/rules.json` (shape in Contract, with `source_digest` instead of a commit SHA) and `rules.golden.json` (the outcome matrix). Required fields come from `asyncapi.yaml` via PyYAML. `tests/unit/test_landing_demo_rules.py` fails on any difference. The landing Vitest engine must reproduce all 162 golden outcomes. A shared module with `web/` was rejected because it would break `web/`'s build context. A regex source parser was rejected because it cannot see guard order.
- **ADR-012** `docs/adr/012-static-marketing-site.md` ships with the implementation PR. It covers:
  - the decision above;
  - the rejected options: GitHub Pages (no response headers, no `frame-ancestors`/HSTS control, first choice until duthaho moved hosting to Cloudflare), Cloudflare Workers Builds Git integration (it deploys on push without waiting for the GitHub gates), Cloudflare Pages (Workers static assets is Cloudflare's current path for new static sites, with the same `_headers` and 404 semantics), `cloudflare/wrangler-action` (a third-party action in the job holding the secret), route in `web/`, S3+CloudFront, Astro/11ty, shared module, regex parser;
  - the consequences: a Cloudflare token in CI (scope set by Hoàng-Security), asset behaviour tied to `compatibility_date`, no PR previews (revisit with a preview-only token or a separate account), per-build CSP hashes, a second Node lockfile, Next upgrades in lockstep with `web/`, and manual Cloudflare setup.

**Hosting change (duthaho, 2026-11-30):** hosting moved from GitHub Pages to Cloudflare Workers at `talentflow.duthaho.dev`. This affects Đông-SA's CI/deploy design and Hoàng-Security's deploy-chain and header rows. Both re-confirmed the changed parts at `plan` (thread `01a22a25`). Their corrections are folded in above: `workers_dev`/`preview_urls`, `_headers` merge semantics, `wrangler dev` for local and E2E, a PR dry-run, `npm exec --no`, and the exact token scope. The app layout, drift guard and test plan are unchanged.

**Decision vs. test plan:** Diễm-QA's draft had AC9 as a live HTTP 200 gate and AC14 as a Vitest parser of backend source. Both follow Đông-SA's design instead: the offline link gate plus a non-gating post-deploy HTTP check, and the generator with pytest and golden matrix. Diễm-QA's assertions (negative controls, parser must fail loudly, no rate-limit pass) carry over to the new mechanism.

### Threat model (Hoàng-Security)

The surface is small (static, no backend, no forms, no analytics, hash-only CSP). The risks that must be right from the start:

| Area | Top risks | Mitigation | AC |
|---|---|---|---|
| Deploy chain | Unprotected `main` lets a pushed `landing.yml` read the token; leaked or over-scoped token; compromised action; `npx` fetching an unpinned `wrangler`; PR or fork code reaching the token | `main` ruleset + CODEOWNERS or a required reviewer (setup step 1); minimal custom token with 90-day expiry; environment secrets in a `main`-only environment, step-level `env:`; SHA pins; exact-pinned `wrangler` via `npm exec --no`; `pull_request` only; Dependabot | AC21, AC23 |
| Edge rewriting | Cloudflare injecting or rewriting content (Web Analytics, Rocket Loader, email obfuscation, Bot Fight Mode / JavaScript Detections, Automatic HTTPS Rewrites, Speed Brain), or a second origin (`*.workers.dev`, version preview URLs) that skips the hostname rules | Hostname Configuration Rule plus zone settings; `no-transform` on HTML; `workers_dev`/`preview_urls` off; post-deploy byte comparison | AC20b, AC23, AC23a |
| CSP | Per-build inline hashes wrong (page breaks) or weakened to `unsafe-inline`; meta placed after a script | Post-build hashing on the uploaded artifact, first-in-`<head>` check, zero runtime violations | AC20, AC20a |
| Privacy | Third-party requests (avatars, badges, Google Fonts); framework writing storage | Self-hosted assets, whole-page runtime checks, ESLint bans | AC13, AC19, AC27 |
| Artifact | Source maps, `.env`, internal hostnames in `out/` | Hygiene test plus secret scan | AC24 |
| Screenshots | Seed has **no candidates**, so real-looking data could slip in | Capture script with a fixed fictional set and tenant guard, metadata stripped, image-by-image review | AC25 |
| Author info | More than name and GitHub published | Content scan | AC26 |

With real response headers, `frame-ancestors 'none'` and HSTS are now enforced (AC20b), and the site has its own origin, so the earlier shared-origin and clickjacking residual risks are closed. Residual risks after mitigation:

| # | Risk | Level | Owner / note |
|---|---|---|---|
| R1 | Direct push to `main` reaches the token | High until setup step 1 is done, then Low | **duthaho decides** ruleset + CODEOWNERS or a required reviewer |
| R2 | `Workers Scripts: Edit` covers every Worker in the account | Medium, accepted with the 90-day expiry | **duthaho accepts**, or uses a separate Cloudflare account for showcase sites |
| R3 | Extra `workers.dev` or preview origin | Low | `workers_dev: false`, `preview_urls: false` |
| R4 | A zone feature is re-enabled later (plan change, Bot Fight Mode) | Low | Post-deploy smoke check, `no-transform` |
| R5 | Unpinned `wrangler` from the registry | Low | `npm exec --no` |
| R6 | New subdomain visible in Certificate Transparency logs | Info | The site is public anyway |

Hoàng-Security will not approve `security_review` unless AC20/20a/20b (effective headers per path, including the 404), AC23 and AC25 pass, and setup step 1 is in place.

### Test plan (Diễm-QA)

The per-AC test plan is in Diễm-QA's comment on the issue (thread `01a22a1b`). In summary:

- **Unit (Vitest):** static-export and config checks, metadata, messages/AST copy check, content claims, demo engine (162 cases), CSP hashing with negative fixtures, workflow lint.
- **Browser (Playwright, production build served at `/` with `_headers` applied):** hero (AC4), 404 with status 404, response headers (AC20b), demo accepted and refused moves, keyboard, privacy (network and storage), reduced motion, CSP runtime, axe at 390 and 1440 including interactive states. Chromium for the full suite, plus Firefox and WebKit smoke tests for demo, keyboard and reduced motion.
- **Lighthouse CI:** home and 404, mobile, 3 runs, median ≥ 95 in every category except the requester-approved 404 SEO exception. LCP, CLS and TBT budgets, plus a summed gzip JS budget before the demo loads (160 KiB, approved below).
- **Python:** `tests/unit/test_landing_demo_rules.py`. The existing `ruff`, pytest (coverage ≥ 85 %) and `web/` gates stay green.
- **Manual (recorded in `qa`):** keyboard-only, 320 px reflow and light/dark theme evidence. VoiceOver/NVDA and real 200 % browser zoom remain unperformed under duthaho's explicit delivery exception below; they are not marked as passed. A post-deploy smoke test remains required on the live URL after deployment.

### Plan approval decisions (addendum, 2026-12-01)

Recorded during DUTH-167 and DUTH-168. They amend the plan above; the rest of AC3–AC27 stands.

**Final QA acceptance decisions:** duthaho approved all four pending items on DUTH-168 in comment
`01a230d0-5f86-73f8-8e3f-c62672b181e1` (2026-12-01):

- AC16: the initial JavaScript budget is **160 KiB**, replacing 100 KB; the existing gate uses 163,840 bytes.
- AC15: omit the SEO threshold for the `noindex` 404 page; all home-page categories and the other three 404 categories remain gated.
- AC17: accept the missing VoiceOver/NVDA and real 200 % browser-zoom evidence for this delivery. This is a requester-approved manual-test exception, not a completed accessibility check or an automated substitute. Keyboard, reflow and axe evidence remains applicable.
- Source access: the repository is now public. QA verifies anonymous access to the repository and pinned proof links before acceptance.

The tested application head is `010da0a087e259804f6c0423e5a1f48bcfd4d20e`; recording these decisions changes documentation only. There are no review-skip labels.

- **Repository protection: option (a′),** chosen by duthaho instead of (a). A ruleset on `main` requires a pull request
  with **0** approvals (every PR is opened by the `duthaho` account), blocks force pushes and deletion, and has no bypass
  and no required status checks. The environment `production` (branch `main` only, no admin bypass) has duthaho as
  required reviewer with "Prevent self-review" off, so every deployment needs duthaho's approval. `.github/CODEOWNERS` still
  ships (AC23) but is not enforced by the ruleset.
- **R2 accepted** by duthaho: the custom token's `Workers Scripts: Edit` covers every Worker in the account. Conditions:
  `main`-only environment, an approval per deployment, a 90-day expiry (current token expires 2027-03-01).
- **Zone `duthaho.dev` unchanged.** duthaho chose not to add the Configuration Rule, Redirect Rule or zone changes from
  Rollout step 5. **AC23a is replaced by C1–C4**, with C5–C6 alongside, checked at `security_review`:
  - C1: no `mailto:` or address-like string in any exported HTML page, including `404.html` (build-blocking test);
  - C2: `Cache-Control: public, max-age=0, must-revalidate, no-transform` on HTML and the 404 response (AC20b);
  - C3: no absolute `http://` URL in `href`/`src` of the built HTML (hygiene test);
  - C4: the post-deploy smoke check compares the `sha256` of `/` and of a 404 response with `out/`, finds no `/cdn-cgi/`
    or `cloudflareinsights` in the body and no `Speculation-Rules` header, and reports any difference as a visible
    warning, without gating;
  - C5: `workers_dev: false` and `preview_urls: false`;
  - C6: `apps/landing/README.md` records the zone deviation, R2, the token rotation and the ruleset/environment setup.

### Sub-issues

| Stage | Issue | Handler | Goal | Acceptance criteria | Depends on |
|---|---|---|---|---|---|
| 1 (`todo`) | Landing page research board and two concept prototypes | Hiếu-FE | Research the category and let duthaho choose the art direction before any build | AC1, AC2. Prototypes are static HTML under `docs/design/DUTH-164/prototypes/` (not the production app), with no third-party requests. Each concept specifies its wordmark, palette (AA-checked), self-hosted type pairing, grid, motion and copy voice. duthaho records the choice on that issue. | Spec PR #56 merged |
| 2 (`backlog`) | Build the landing page and deploy it to talentflow.duthaho.dev | Hiếu-FE (workflow reviewed with Đà-DevOps if needed) | Ship the chosen concept as `apps/landing` with the demo, drift guard, CI and deploy | AC3–AC27 including AC20b and AC23a. One PR, organised in commits: app shell and content → demo engine with the generator and pytest → screenshots capture → CSP, `_headers` and hygiene → `wrangler.jsonc`, `landing.yml`, Dependabot and `CODEOWNERS` → ADR-012 and READMEs. Path: `code_review` → `security_review` (required, no skip) → `qa` → `in_review`. | Stage 1 done with the concept chosen. First deploy also needs duthaho's setup checklist (Rollout), and step 1 must be done before the secrets are created. |

Out of scope, recorded as follow-ups for DUTH-43: pin actions by SHA in the existing workflows (`ci.yml`, `security.yml`, `infrastructure.yml`), and the repo licence decision (duthaho).
