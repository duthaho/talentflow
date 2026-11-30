# DUTH-164: Marketing landing page for TalentFlow

## Context and problem

TalentFlow has a full hiring flow, an event-driven backend and a pattern catalog in the README. None of it is visible to someone who has not cloned the repo and run `docker compose up`. duthaho wants a public landing page that explains what TalentFlow is within a few seconds and makes it worth trying. It should meet a "$10k agency build" bar for design, copy, motion, performance and accessibility, and it must not read as a generic SaaS template (request on DUTH-163, 2026-11-30).

State of `main` at `79c656b`:

- The only frontend is `web/` (Next.js 16, React 19, Tailwind 4, shadcn/ui; ADR-004). Its `/` route is the authenticated pipeline board, and every page except `/careers/<slug>` needs Keycloak and the API.
- The candidate lifecycle is the explicit state machine in `app/modules/workflow/domain/candidate_state_machine.py` (9 stages, 3 terminal). Integration events are catalogued in `docs/events/asyncapi.yaml` (ADR-006), e.g. `candidate_case.stage_changed.v1`.
- The README pattern catalog lists 21 implemented patterns, each with code, tests and ADR links.
- Runtime is local-only (DUTH-43 decision 1). Nothing is publicly hosted today.
- The repo has no `LICENSE` file, and `docs/events/asyncapi.yaml` declares "Proprietary showcase". The code is public on GitHub but is **not** open source. The supporting stack (Postgres, Keycloak, RabbitMQ, etc.) is.

## Decisions from the requester (duthaho, on this issue, 2026-11-30)

1. **Hosting:** static build deployed to GitHub Pages. No backend.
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
- A custom domain. It can be added later by changing one config value and a CNAME (see Rollout).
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

The plan step delivers a research board in `docs/design/DUTH-164/research.md`: screenshots, captured on a stated date, of the current homepages of at least 8 HR/ATS products (Greenhouse, Lever, Ashby, Workable, Teamtailor, SmartRecruiters, Recruitee, BambooHR) and 4 developer-tool or infra sites known for distinctive design. Each one is annotated with its hero structure, CTA, proof device, type, motion and what it does well. This spec records the recurring category patterns the board must confirm or correct. Desk search on 2026-11-30 found mostly vendor-authored comparisons and template galleries, not independent teardowns, so first-hand capture is required ([SaaSFrame ATS gallery](https://www.saasframe.io/landing-page-examples/recruiting-applicant-tracking-systems), [UX Planet: 250 SaaS landing pages](https://uxplanet.org/i-reviewed-250-saas-landing-pages-avoid-these-10-common-design-mistakes-a1a8499e6ee8)).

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
- AC6: Given an unknown path under the site, when requested on GitHub Pages, then the custom 404 page is served, styled in the concept, with a link home.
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

- AC15: Given Lighthouse CI on mobile emulation (3 runs, median), when it runs on the home page and the 404, then Performance, Accessibility, Best Practices and SEO are each ≥ 95.
- AC16: Given the same runs, then LCP < 2.5 s, CLS < 0.1 and TBT < 200 ms (lab proxy for INP < 200 ms), and the initial JavaScript before the demo loads is ≤ 100 KB gzip.
- AC17: Given axe-core in Playwright on the home page (with the demo open) and the 404, at 390 px and 1440 px, when it runs, then it reports zero violations of WCAG 2.2 A/AA rules. A manual check (keyboard-only pass, VoiceOver or NVDA pass, 200 % zoom and 320 px reflow) is recorded in the QA comment.
- AC18: Given `prefers-reduced-motion: reduce`, when the page is used, then no transform, scroll-linked or path-draw animation runs, and every state change is still communicated (Playwright test with emulated media).
- AC19: Given the deployed page, when its requests are inspected, then every request goes to the site's own origin (fonts and images self-hosted, no third-party scripts), and no cookies are set.
- AC20: Given the built HTML, when inspected, then every page carries a meta Content-Security-Policy with `default-src 'self'`, `script-src 'self'` plus `sha256-` hashes only, **no `'unsafe-inline'` and no `'unsafe-eval'` in `script-src`**, `connect-src 'self'`, `object-src 'none'`, `base-uri 'self'` and `form-action 'none'`. Next's inline scripts change per build, so the hashes are computed by a post-build step from the exported HTML, and a test fails the build if any inline script lacks a matching hash. `frame-ancestors` cannot be set from a meta tag; this is documented as a GitHub Pages limitation. The CSP also sets `img-src 'self' data:`, `font-src 'self'`, `style-src 'self'`, `frame-src 'none'`, `worker-src 'none'` and `manifest-src 'self'`, plus `<meta name="referrer" content="strict-origin-when-cross-origin">`. Components use no inline `style` attributes; dynamic values go through classes or CSS variables set via CSSOM. A framework-emitted inline style that cannot be avoided is documented in the PR and decided at `security_review`.
- AC20a: Given every exported page including `404.html`, when inspected, then the CSP meta is the first element of `<head>` after `<meta charset>`, no `on*=` attribute or `javascript:` URL exists, and a Playwright run over the production build records zero `securitypolicyviolation` events across scroll, demo use, reset and the 404.

Delivery:

- AC21: Given a merge to `main` that touches `apps/landing/**`, when the Pages workflow runs, then it builds, tests and deploys to GitHub Pages. PRs run build, lint, unit tests, Lighthouse CI and axe but never deploy.
- AC22: Given the repo docs, when read, then ADR-012 records the static-site and hosting decision, `apps/landing/README.md` covers local dev, build, tests and deploy, and the root README links the live page.

Security (from the threat model at `plan`):

- AC23: Given `.github/workflows/landing.yml`, when checked in the PR job (`zizmor` or `actionlint` plus a SHA-pin test), then every `uses:` is pinned to a 40-char SHA, top-level `permissions: {}`, `pages: write` and `id-token: write` exist only on the deploy job, there is no `pull_request_target` or `workflow_run`, the deploy job has `environment: github-pages` and a `main`-only guard, checkout uses `persist-credentials: false`, no secrets are used, no user-controlled `${{ github.event.* }}` is interpolated into `run:`, and `.github/dependabot.yml` covers `github-actions` and npm in `apps/landing`.
- AC24: Given the build output `out/`, when the hygiene test runs, then it contains no `*.map` or `.env*` files, only allow-listed `NEXT_PUBLIC_*` values, a clean secret scan, and `localhost`/`127.0.0.1`/`:8000` only in the allow-listed quick-start text.
- AC25: Given the product screenshots and OG image, when produced, then a Playwright capture script generated them from a freshly seeded stack with a fixed list of fictional candidates (RFC 2606 or `.local` emails, no phone numbers), it refuses to run against any other tenant or candidate set, metadata is stripped (tested), the capture commit is recorded in the PR, and `security_review` checks every image.
- AC26: Given the source and `out/`, when scanned, then author info is limited to the name and GitHub profile URL, with no email, phone or hotlinked photo (test, with an allow-list for `*@talentflow.local` in screenshot alt text).
- AC27: Given `apps/landing/src`, when ESLint runs, then `dangerouslySetInnerHTML` and the storage, network and eval APIs (`localStorage`, `sessionStorage`, `document.cookie`, `indexedDB`, `fetch`, `XMLHttpRequest`, `WebSocket`, `EventSource`, `navigator.sendBeacon`, `navigator.serviceWorker`, `eval`, `Function`) are errors.

## Reviews at plan

| Who | When | What they deliver |
|---|---|---|
| Đông-SA | `plan` | Confirms `apps/landing` placement and the static-export/Pages architecture. Decides the drift-guard design (one shared rules module for `web/` and `apps/landing`, or two guarded mirrors) and records it in the landing ADR. |
| Hoàng-Security | `plan`, then `security_review` on the implementation PR | Threat model for the first publicly hosted surface: the Pages deploy workflow (`pages: write`, `id-token: write` scoped to the deploy job, actions pinned by SHA, no secrets), the meta CSP and its hash generation (AC20), the no-third-party/no-storage guarantee (AC13, AC19), screenshot PII (seed data only) and public author info. **The implementation PR goes through `security_review`; no `skip-security`.** |
| Diễm-QA | `plan`, then `qa` | Test plan for AC10–AC18: demo rule cases, keyboard and screen-reader passes, reduced motion, Lighthouse and axe in CI. Runs and records the manual a11y pass (AC17) in `qa`. |
| Hiếu-FE | `plan` (prototypes), then `in_progress` | Builds the two concept prototypes (AC2), then implements the chosen concept. |
| Trung-PM | `code_review` | Code review, including design review against the "patterns to avoid" table. |

## Constraints

- **Stack:** Next.js (same major as `web/`) with `output: "export"`, TypeScript strict, Tailwind 4. No shadcn dependency is required. Components are bespoke to the concept. Any animation library must be justified against the JS budget. CSS and WAAPI come first.
- **GitHub Pages:** project-site URL `https://duthaho.github.io/talentflow/`, so the build uses `basePath`/`assetPrefix` from one config value. GitHub Pages cannot set response headers, so the CSP is a meta tag, and `frame-ancestors` and HSTS settings are GitHub's.
- **Deploy workflow:** a separate workflow (e.g. `.github/workflows/landing.yml`) with minimal permissions (`contents: read`, `pages: write`, `id-token: write`) only on the deploy job, actions pinned by SHA, path-filtered to `apps/landing/**` and the drift-test inputs.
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
- **Pages config needs a human step.** Enabling GitHub Pages with the "GitHub Actions" source in repo settings is done by duthaho. Until then, the deploy job fails while PR checks still pass.
- **Screenshot staleness.** Captured UI drifts as `web/` evolves. A script captures them from the seeded stack (Playwright) so they can be regenerated, and the commit they were taken at is recorded.

## Open questions

None open. All 8 scoping questions were answered by duthaho on 2026-11-30. The concept choice (AC2) is a planned decision in the stage-1 sub-issue, not an open scope question.

## Rollout and rollback

- **Rollout:** PRs build and test only. The first merge to `main` with the Pages workflow deploys after duthaho enables Pages (Settings → Pages → Source: GitHub Actions). The root README links the URL once it is live.
- **Custom domain later:** set `LANDING_SITE_URL=https://<domain>`, add `public/CNAME`, and configure DNS. Verify the domain in GitHub Pages settings *before* pointing DNS, and remove the DNS record when the domain is dropped, to prevent subdomain takeover.
- **Human setup checklist (duthaho, before the first deploy):** Settings → Pages → Source: GitHub Actions; Settings → Environments → `github-pages` deployment branches: `main` only; Enforce HTTPS on; no leftover `gh-pages` branch.
- **Rollback:** re-run the deploy workflow on an earlier commit (Pages serves the last successful deployment), or disable Pages in repo settings to take the site down. The app is isolated in `apps/landing` with no runtime coupling, so reverting its PR has no effect on `web/` or the API.

## Plan

Inputs on this issue (thread `01a22a1b`, 2026-11-30): technical design by Đông-SA, threat model by Hoàng-Security, test plan by Diễm-QA. This section consolidates them. Where they differed, the decision is stated.

### Design summary (Đông-SA)

- **App:** `apps/landing` is a standalone npm package with its own `package-lock.json`, not an npm workspace, so `web/`'s lockfile and Docker build context stay untouched. It uses Next `16.4.6` (same as `web/`), Node 22, `output: "export"`, `trailingSlash: true`, `images.unoptimized`, `poweredByHeader: false`. It is not added to `docker-compose.yml`.
- **One config value:** `LANDING_SITE_URL` (default `https://duthaho.github.io/talentflow`) drives `basePath`/`assetPrefix`, canonical, OG, `sitemap.xml` and `robots.txt`. `404.html` sits at the artifact root. `actions/deploy-pages` needs no `.nojekyll`.
- **CI:** a new `.github/workflows/landing.yml`, leaving `ci.yml` unchanged:
  - `verify` (PR and push): `npm ci`, lint, typecheck, Vitest, build, post-build CSP hashing and its test, offline link check, then upload `out/`.
  - `quality` (needs `verify`): serves `out/` under `/talentflow/` with an in-repo static server, then runs Playwright with axe, reduced motion, privacy and CSP checks, then Lighthouse CI (`@lhci/cli` devDependency, `upload.target: filesystem`).
  - `deploy` (needs `quality`, push to `main` or `workflow_dispatch` only): `environment: github-pages`, `concurrency: pages` without cancel, deploys the tested artifact without rebuilding.
  - The workflow is path-filtered and is **not** a required check (a skipped required check hangs as pending). The drift guard therefore runs in the Python suite, which runs on every PR.
- **Drift guard (option C, decided):** `scripts/landing_demo_rules.py` (`make landing-rules`) runs the real `TransitionCandidateHandler.handle` with in-memory fakes for its four ports over all 9×9×{approved_offer} = 162 cases. It writes `apps/landing/src/demo/rules.json` (shape in Contract, with `source_digest` instead of a commit SHA) and `rules.golden.json` (the outcome matrix). Required fields come from `asyncapi.yaml` via PyYAML. `tests/unit/test_landing_demo_rules.py` fails on any difference. The landing Vitest engine must reproduce all 162 golden outcomes. A shared module with `web/` was rejected because it would break `web/`'s build context. A regex source parser was rejected because it cannot see guard order.
- **ADR-012** `docs/adr/012-static-marketing-site.md` ships with the implementation PR. It covers the decision above, the rejected options (route in `web/`, Cloudflare/Netlify/Vercel, S3+CloudFront, Astro/11ty, shared module, regex parser) and the consequences (no response headers, so no `frame-ancestors`, `Permissions-Policy` or HSTS control; per-build CSP hashes; a second Node lockfile; Next upgrades in lockstep with `web/`; manual Pages enablement).

**Decision vs. test plan:** Diễm-QA's draft had AC9 as a live HTTP 200 gate and AC14 as a Vitest parser of backend source. Both follow Đông-SA's design instead: the offline link gate plus a non-gating post-deploy HTTP check, and the generator with pytest and golden matrix. Diễm-QA's assertions (negative controls, parser must fail loudly, no rate-limit pass) carry over to the new mechanism.

### Threat model (Hoàng-Security)

The surface is small (static, no backend, no forms, no analytics, hash-only CSP). The risks that must be right from the start:

| Area | Top risks | Mitigation | AC |
|---|---|---|---|
| Deploy chain | Compromised or retagged action in a job with `pages`/`id-token`; PR or fork code reaching deploy; deploy from a non-`main` branch | SHA pins, minimal actions, `permissions: {}`, deploy-only write scopes, `pull_request` only, `github-pages` environment limited to `main`, Dependabot | AC21, AC23 |
| CSP | Per-build inline hashes wrong (page breaks) or weakened to `unsafe-inline`; meta placed after a script | Post-build hashing on the uploaded artifact, first-in-`<head>` check, zero runtime violations | AC20, AC20a |
| Privacy | Third-party requests (avatars, badges, Google Fonts); framework writing storage | Self-hosted assets, whole-page runtime checks, ESLint bans | AC13, AC19, AC27 |
| Artifact | Source maps, `.env`, internal hostnames in `out/` | Hygiene test plus secret scan | AC24 |
| Screenshots | Seed has **no candidates**, so real-looking data could slip in | Capture script with a fixed fictional set and tenant guard, metadata stripped, image-by-image review | AC25 |
| Author info | More than name and GitHub published | Content scan | AC26 |

Accepted residual risks: no `frame-ancestors` (no sensitive actions on the page), and `'self'` being the shared `duthaho.github.io` origin (hash-only `script-src`). Hoàng-Security will not approve `security_review` unless AC20/20a, AC23 and AC25 pass.

### Test plan (Diễm-QA)

The per-AC test plan is in Diễm-QA's comment on the issue (thread `01a22a1b`). In summary:

- **Unit (Vitest):** static-export and config checks, metadata, messages/AST copy check, content claims, demo engine (162 cases), CSP hashing with negative fixtures, workflow lint.
- **Browser (Playwright, production build under `/talentflow/`):** hero (AC4), 404, demo accepted and refused moves, keyboard, privacy (network and storage), reduced motion, CSP runtime, axe at 390 and 1440 including interactive states. Chromium for the full suite, plus Firefox and WebKit smoke tests for demo, keyboard and reduced motion.
- **Lighthouse CI:** home and 404, mobile, 3 runs, median ≥ 95 in every category. LCP, CLS and TBT budgets, plus a summed gzip JS budget before the demo loads.
- **Python:** `tests/unit/test_landing_demo_rules.py`. The existing `ruff`, pytest (coverage ≥ 85 %) and `web/` gates stay green.
- **Manual (recorded in `qa`):** keyboard-only, VoiceOver or NVDA, 200 % zoom, 320 px reflow, light and dark themes, and a post-deploy smoke test on the live URL. AC17 is not signed off without a real screen-reader pass.

### Sub-issues

| Stage | Issue | Handler | Goal | Acceptance criteria | Depends on |
|---|---|---|---|---|---|
| 1 (`todo`) | Landing page research board and two concept prototypes | Hiếu-FE | Research the category and let duthaho choose the art direction before any build | AC1, AC2. Prototypes are static HTML under `docs/design/DUTH-164/prototypes/` (not the production app), with no third-party requests. Each concept specifies its wordmark, palette (AA-checked), self-hosted type pairing, grid, motion and copy voice. duthaho records the choice on that issue. | Spec PR #56 merged |
| 2 (`backlog`) | Build the landing page and deploy it to GitHub Pages | Hiếu-FE (workflow reviewed with Đà-DevOps if needed) | Ship the chosen concept as `apps/landing` with the demo, drift guard, CI and deploy | AC3–AC27. One PR, organised in commits: app shell and content → demo engine with the generator and pytest → screenshots capture → CSP and hygiene → `landing.yml` and Dependabot → ADR-012 and READMEs. Path: `code_review` → `security_review` (required, no skip) → `qa` → `in_review`. | Stage 1 done with the concept chosen. First deploy also needs duthaho's setup checklist (Rollout). |

Out of scope, recorded as follow-ups for DUTH-43: pin actions by SHA in the existing workflows (`ci.yml`, `security.yml`, `infrastructure.yml`), and the repo licence decision (duthaho).
