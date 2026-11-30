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

**Drift guard:** the rules live in `apps/landing` as one JSON file (see Contract). A Vitest test in `apps/landing` reads the backend sources, the same way `web/src/lib/pipeline/stages.test.ts` does today, and asserts that: the transition table equals `_ALLOWED_TRANSITIONS`; the offer-guard stage set and both refusal messages equal those in `transition_candidate.py`; and the envelope fields equal the required fields of `CandidateCaseStageChangedData` in `docs/events/asyncapi.yaml`. A backend change that makes the demo untruthful fails CI. Whether `apps/landing` and `web/` share one rules module instead of each keeping a mirror is decided by Đông-SA at `plan` (see Reviews at plan).

## Contract

There is no API contract: the landing page calls nothing. The only contract is the demo rules file `apps/landing/src/demo/rules.json`, guarded by the drift test:

```json
{
  "source_commit": "<sha the file was checked against>",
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

Research and design (verified at the `plan` step):

- AC1: Given the plan, when duthaho reviews it, then `docs/design/DUTH-164/research.md` contains dated, annotated captures of ≥ 8 HR/ATS and ≥ 4 other homepages, and a confirmed "patterns to avoid" list.
- AC2: Given the plan, when duthaho reviews it, then both concepts exist as HTML prototypes of hero + demo at 390 px and 1440 px, with screenshots attached to the issue, and duthaho's choice is recorded on the issue before implementation starts.

Page and content:

- AC3: Given `apps/landing`, when `npm run build` runs, then it produces a fully static export (no server runtime, no API routes), and the build fails on TypeScript or ESLint errors.
- AC4: Given the deployed page at 390 px, when it first renders, then the headline, one-line positioning, "Try the demo" and "View the source" are visible without scrolling.
- AC5: Given the page, when inspected, then it has `lang="en"`, a unique `<title>` and meta description, a canonical URL, Open Graph and Twitter card tags with a 1200×630 image, `robots.txt`, `sitemap.xml`, a favicon set (SVG, ICO and apple-touch) and a web manifest.
- AC6: Given an unknown path under the site, when requested on GitHub Pages, then the custom 404 page is served, styled in the concept, with a link home.
- AC7: Given every visible string, when the source is inspected, then it comes from one English messages module keyed by ID, and no component holds hard-coded copy.
- AC8: Given the page copy, when reviewed, then it never calls TalentFlow itself "open source", and it states no customer counts, logos, testimonials or other unverifiable claims.
- AC9: Given the "Under the hood" items, when each link is followed, then it resolves (HTTP 200) to the code, test or ADR on GitHub at a pinned commit. A CI link check enforces this.

Interactive demo:

- AC10: Given the demo, when a visitor moves a candidate along an allowed transition, then the card moves, the version increments, an audit entry appears, and a `candidate_case.stage_changed.v1` envelope with the correct `from_stage`, `to_stage` and `version` is shown.
- AC11: Given the demo, when a visitor attempts a move the generic stage command refuses, then the move is refused, the card stays, and the API's reason for that rule is shown and announced to assistive technology. At least these cases are tested: `applied → hired` and `hired → withdrawn` (state machine; `hired → offer_*` gets the offer-flow message because that guard runs first); `interviewing → offer_pending_approval` and `offer_pending_approval → offer_approved` (offer-flow guard).
- AC11a: Given the seeded `offer_approved` candidate with an approved offer, when the visitor moves them to `hired`, then the move is accepted. Given a sample candidate in `offer_approved` with `approved_offer: false` (unit test only), then the move is refused with the approved-offer message.
- AC12: Given only a keyboard, when a visitor uses the demo, then every action available by pointer (select a card, move it, reset) is reachable and operable with a visible focus indicator, and no action depends on drag.
- AC13: Given the demo in use, when network requests and storage are inspected, then the demo makes zero network requests and writes nothing to cookies, `localStorage` or `sessionStorage`. Reset restores the initial data.
- AC14: Given a change to `_ALLOWED_TRANSITIONS`, to the offer-stage set or refusal messages in `transition_candidate.py`, or to the required fields of `CandidateCaseStageChangedData`, when CI runs, then the drift test fails until `rules.json` is updated.

Quality bars (enforced in CI on the production build):

- AC15: Given Lighthouse CI on mobile emulation (3 runs, median), when it runs on the home page and the 404, then Performance, Accessibility, Best Practices and SEO are each ≥ 95.
- AC16: Given the same runs, then LCP < 2.5 s, CLS < 0.1 and TBT < 200 ms (lab proxy for INP < 200 ms), and the initial JavaScript before the demo loads is ≤ 100 KB gzip.
- AC17: Given axe-core in Playwright on the home page (with the demo open) and the 404, at 390 px and 1440 px, when it runs, then it reports zero violations of WCAG 2.2 A/AA rules. A manual check (keyboard-only pass, VoiceOver or NVDA pass, 200 % zoom and 320 px reflow) is recorded in the QA comment.
- AC18: Given `prefers-reduced-motion: reduce`, when the page is used, then no transform, scroll-linked or path-draw animation runs, and every state change is still communicated (Playwright test with emulated media).
- AC19: Given the deployed page, when its requests are inspected, then every request goes to the site's own origin (fonts and images self-hosted, no third-party scripts), and no cookies are set.
- AC20: Given the built HTML, when inspected, then every page carries a meta Content-Security-Policy with `default-src 'self'`, `script-src 'self'` plus `sha256-` hashes only, **no `'unsafe-inline'` and no `'unsafe-eval'` in `script-src`**, `connect-src 'self'`, `object-src 'none'`, `base-uri 'self'` and `form-action 'none'`. Next's inline scripts change per build, so the hashes are computed by a post-build step from the exported HTML, and a test fails the build if any inline script lacks a matching hash. `frame-ancestors` cannot be set from a meta tag; this is documented as a GitHub Pages limitation.

Delivery:

- AC21: Given a merge to `main` that touches `apps/landing/**`, when the Pages workflow runs, then it builds, tests and deploys to GitHub Pages. PRs run build, lint, unit tests, Lighthouse CI and axe but never deploy.
- AC22: Given the repo docs, when read, then an ADR records the static-site and hosting decision, `apps/landing/README.md` covers local dev, build, tests and deploy, and the root README links the live page.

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

None open. All 8 scoping questions were answered by duthaho on 2026-11-30. The concept choice (AC2) is a planned decision at the `plan` step, not an open scope question.

## Rollout and rollback

- **Rollout:** PRs build and test only. The first merge to `main` with the Pages workflow deploys after duthaho enables Pages (Settings → Pages → Source: GitHub Actions). The root README links the URL once it is live.
- **Custom domain later:** set the base path to empty, add `public/CNAME`, and configure DNS. This is one config change plus DNS.
- **Rollback:** re-run the deploy workflow on an earlier commit (Pages serves the last successful deployment), or disable Pages in repo settings to take the site down. The app is isolated in `apps/landing` with no runtime coupling, so reverting its PR has no effect on `web/` or the API.

## Plan

(added at the `plan` step: design summary or link, test plan, threat model, sub-issues by stage)
