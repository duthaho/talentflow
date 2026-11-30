# DUTH-164 concept prototypes (round 2)

Two static HTML prototypes of the full landing page. duthaho picks the art direction from them before stage 2 builds `apps/landing`. They are design artefacts, not the production app. The research behind them is in `../research.md`.

Round 1 (hero and demo, mostly type) was rejected as too plain. Round 2 follows the brief on DUTH-166:

- every hero has a dominant visual covering at least half the screen;
- every section has a visual of its own;
- the real product UI is used as material;
- each concept has 2–3 signature animations;
- the page is written as real marketing copy.

## Run

```sh
python3 -m http.server 8801 --bind 127.0.0.1 --directory docs/design/DUTH-164/prototypes
# http://127.0.0.1:8801/case-file/index.html
# http://127.0.0.1:8801/signal-path/index.html
# add ?theme=light or ?theme=dark to force a theme (other values are ignored)

node docs/design/DUTH-164/prototypes/contrast.mjs
NODE_PATH=<node_modules with playwright> node docs/design/DUTH-164/prototypes/check-layout.cjs
NODE_PATH=<node_modules with playwright> node docs/design/DUTH-164/prototypes/check-pause.cjs
```

No build step and no runtime dependency.

## The real UI, without screenshots in the repo

The product visuals are TalentFlow's own `web/` screens, not mock-ups and not images:

- `capture/harness/` renders the real `PipelineBoard`, `CandidateDetail`, `OffersWorkspace` and `PipelineReportView` components inside the real `AppShell`. Data comes from an injected fake API with fictional people only: names from the demo seed list, `@example.test` addresses, and a "Sample Tenant".
- `capture/snapshot-ui.cjs` copies the harness into `web/` for the run only, starts `next dev`, and freezes each screen in light and dark as **script-free HTML** in `prototypes/ui/`, together with the compiled CSS. Inline `style` attributes become class rules, so the snapshots run under `style-src 'self'`. When it finishes, it stops the server and removes the harness from `web/`.
  ```sh
  NODE_PATH=web/node_modules node docs/design/DUTH-164/capture/snapshot-ui.cjs
  ```
  The script rebuilds `prototypes/ui/` from scratch and keeps only `fonts/OFL-geist.txt`, so do not add hand-made files there. The temporary route path is in `.gitignore`, in case a run is killed before it cleans up.
- `shared/ui-frame.js` embeds the snapshots as sandboxed iframes (`sandbox="allow-same-origin"`, no scripts, `aria-hidden`). It crops and zooms them, swaps light and dark with the theme, and moves a **real board card** between columns with a FLIP animation for the hero sequences.
- Each visual has its own `role="img"` text alternative on the parent figure.

No image file is committed. Screenshots and recordings are attached to DUTH-166 only.

## Libraries

None (0 KB). Every effect uses CSS, including scroll-driven `animation-timeline: view()` with an IntersectionObserver fallback, plus the Web Animations API, SVG and CSS 3D transforms.

The brief allowed GSAP, Three.js, Lottie or Rive. Nothing here needed them, and adding none keeps the "no third-party requests" check trivial. If stage 2 wants physics or WebGL depth, GSAP/ScrollTrigger and Three.js are the candidates to evaluate.

## Shared

- **Demo engine** (`shared/demo-engine.js`): six fictional candidates, in memory only. It checks moves in the API's order: offer-flow guard, then approved-offer guard, then state machine. A refused move shows the API's exact `422` detail. The rules are hand-mirrored for the prototype; stage 2 generates them (`rules.json` and its drift guard, AC14). The page no longer shows the JSON envelope or version tags; what the server does is told visually.
- **Motion helpers** (`shared/motion.js`): reveal on view, count-up, typed terminal, copy button, theme toggle, and a pausable hero loop. The hero sequences have a Pause control (WCAG 2.2.2) and also pause off-screen. While paused, the hero does not change at all: each sequence advances only through `ctl.wait()` (a timer that counts playing time only) and `ctl.step()` (which waits for Play), and every running CSS or Web animation in the hero, including the card move inside the board iframe, is paused and resumed where it stopped.
- **Keyboard**: every demo move works without a pointer. In Case File, Move opens a menu (arrow keys, Esc). In Signal Path, you select a card, then press "Move here" on a stage (Esc cancels). Results are announced in a live region.
- **Privacy**: CSP meta `default-src 'self'; frame-src 'self'; connect-src 'none'`. Fonts are self-hosted, there are no analytics and nothing is written to storage.
- **Fonts**: latin `woff2` subsets from Fontsource 5.3.0. The snapshots carry Geist, which `web/` uses. All are SIL OFL 1.1; the licence texts are in `fonts/` and `ui/fonts/`.
- **Content**: the figures are illustrative and labelled as such. Testimonials use fictional personas and say so. There are no real company logos and no quotes attributed to real people.

## Concept A: The Case File

The page is a dossier on the desk. The product's real screens are the sheets in the file.

| | |
|---|---|
| **Hero visual** | A desk composition about 58 % of the width at 1440 px; on mobile it sits right under the headline. It holds a manila folder, the real candidate record clipped on top, and the real board as the open case. A magnifier sits over the real audit timeline, with a case log slip and a handwritten note. |
| **Signature 1: the case moves** | Lena Fischer's real board card travels Applied → Screening → Interviewing → Offer pending → Offer approved, lifting and settling at each step (FLIP). Each move types a line into the case log. Then a vermilion **HIRED · ON THE RECORD** seal is pressed onto the file. It loops, and can be paused. |
| **Signature 2: the magnifier** | In "Ask the file, not the team", a magnifier follows the real audit timeline down, entry by entry, as the section scrolls. It is scroll-linked, not scroll-jacked. |
| **Signature 3: dealing the file** | In "The real screens", four real screens are dealt onto the desk from a stack with a CSS scroll timeline, each with a handwritten note. |
| **Also** | The demo stamps MOVED or REFUSED on the row, with a three-tick "what just happened" sheet. The feature cards' line art draws itself in. Stats count up. The terminal types out. |
| **Wordmark** | A seal glyph (double ring and tick in vermilion) and "Talent*Flow*" in Instrument Serif, with "Flow" in italic vermilion. |
| **Palette (light)** | paper `#f3eee4`, paper-2 `#e9e1d1`, manila `#e7d4a6`, desk `#ddd2bc`, ink `#1b1a17`, ink-2 `#57524a`, stamp `#a3290f`, ok `#1f5c3a`, focus `#1d4ed8` |
| **Palette (dark)** | paper `#17150f`, paper-2 `#211e17`, manila `#3b3122`, desk `#0d0b08`, ink `#ede6d8`, ink-2 `#b2a994`, stamp `#ff6f52`, ok `#7fd3a2`, focus `#93b4ff` |
| **Type** | Instrument Serif 400 and italic for display, names and notes; Hanken Grotesk 400/600/800 for text and UI. The terminal uses the system monospace font, with no third font downloaded. |
| **Grid** | 12 columns, with margins of `clamp(1.25rem, 5vw, 5.5rem)`. In the hero, copy takes 5 columns and the desk 7. The spread uses an 8 + 4 / 4 + 4 desk arrangement. Below 1000 px everything is a single column. |
| **Reduced motion** | The hero shows the finished case (card in Offer approved, log filled, seal on) with no Pause button. The magnifier stays at the first entry. The spread is shown already dealt. Reveals, count-ups and typing appear complete. |
| **Voice** | Warm, precise, documentary. "Every hire tells a story. We keep the record." |
| **Risk** | Paper and serif can read as "magazine". The real UI on every sheet keeps it a product. |

## Concept B: Signal Path

The page is an exploded systems view. A stage change is a signal of light that drops through every layer of the system.

| | |
|---|---|
| **Hero visual** | An exploded 3D stack about 58 % of the width at 1440 px; on mobile it sits right under the headline. The real board is the top layer. Below it are the rules (a stage graph), the record (two tables written together) and delivery (outbox lanes to email and webhooks). A legend beside it names each step. |
| **Signature 1: the signal drop** | Lena Fischer's real card moves on the top layer. An amber beam then drops through the stack, lighting each layer and its legend line in turn, and "Email sent" and "Webhook delivered" chips land. This runs four times, once per stage, then resets. It loops and can be paused. |
| **Signature 2: the stack opens** | In "How it works", a stack of four layers with the real candidate record on top pulls apart as you scroll (named view timeline), while the step beside it lights up. The scene is `position: sticky`; scrolling is never captured. |
| **Signature 3: the circuit** | In the demo, an accepted move sends a glowing dot down the path, lighting card → rules → record → delivery. A refused move stops and shakes at Rules and shows the API's reason. |
| **Also** | The readout counts up with self-drawing sparklines. The product section shows three real screens on a light table, with zoom callouts that pop in. The terminal types out. |
| **Wordmark** | A node, a bent path and an amber end node, followed by lower-case "talentflow" in Hanken Grotesk 800. |
| **Palette (dark, default)** | bg `#0b0d0f`, bg-2 `#111417`, panel `#15191d`, line `#262b31`, line-2 `#3a4149`, text `#eceef0`, muted `#9aa3ad`, signal `#f2b134`, fail `#ff7a6b`, focus `#7cc4ff` |
| **Palette (light)** | bg `#f4f5f2`, bg-2 `#eceee9`, panel `#ffffff`, text `#121416`, muted `#555c63`, signal `#8a4b00`, fail `#b42318`, focus `#0b5cad` |
| **Type** | Hanken Grotesk 400/600/800 for display and text; JetBrains Mono 400/500 for labels, legend and terminal. |
| **Grid** | A visible 72 px engineering grid with numbered section tags (02–06) and layer tags (L0–L3). In the hero, copy takes 5 columns and the rig 7. Below 1100 px everything is a single column. |
| **Reduced motion** | The hero shows the end state: all layers lit, chips shown, no Pause button. The stack is shown already open. The circuit lights instantly. |
| **Voice** | Confident, kinetic, short sentences. "Move a candidate. Watch the whole system answer." |
| **Risk** | A tilted product UI is close to a known template. Here the tilt exists to show the layers underneath, which carry the message, and there is no gradient blob. Dark technical pages are common among dev tools; the amber signal and the layered story keep this one distinct. |

## Verification (2026-11-30)

- Playwright, Chromium, 390 × 844 and 1440 × 900, light and dark, with demo moves:
  - 262 requests, **0 third-party**.
  - 0 CSP violations or page errors.
  - No cookies; `localStorage` and `sessionStorage` empty; no service worker.
  - `scrollWidth` equals `clientWidth` in all 8 combinations.
- Reduced motion: no running animation longer than 1 ms on either page after a full scroll.
- axe-core (WCAG 2.0, 2.1 and 2.2 A + AA rules) at 390 and 1440 px, light and dark, after a full scroll and an interaction: 0 violations. The snapshot iframes are decorative and `aria-hidden`; the real screens inside them are covered by `web/`'s own tests.
- `check-pause.cjs`: 60/60 PASS. Each concept is paused at 5 points, including in the middle of a card move and just before the board resets. For 4.5 s it checks that the hero DOM, board card positions and every animation clock stay unchanged, with 0 running animations, and that Play resumes. On the previous head `ca74bd8` it fails 30 checks (exit 1).
- `check-layout.cjs`: 16/16 PASS. It checks for no horizontal scroll at 390 px before and after moves, and that `?theme=` only accepts `light` or `dark`.
- `contrast.mjs`: 84/84 pairs pass. Text is at least 4.5:1, focus indicators at least 3:1, and the terminal colours are included.
- Keyboard-only: both demos complete an accepted move and a refused move. Esc closes the menu (A) or clears the selection (B) and returns focus.
