# DUTH-164 concept prototypes

Two static HTML prototypes of the hero and the demo section, for duthaho to choose the art direction before stage 2 builds `apps/landing`. They are throwaway design artefacts, not the production app. The research behind them is in `../research.md`.

## Run

```sh
python3 -m http.server 8801 --bind 127.0.0.1 --directory docs/design/DUTH-164/prototypes
# http://127.0.0.1:8801/case-file/index.html
# http://127.0.0.1:8801/signal-path/index.html
# add ?theme=light or ?theme=dark to force a theme
node docs/design/DUTH-164/prototypes/contrast.mjs   # WCAG contrast of every token pair, exits 1 on failure
NODE_PATH=<node_modules with playwright> node docs/design/DUTH-164/prototypes/check-layout.cjs
# no horizontal scroll at 390 px (light + dark, before and after moves) and ?theme= limited to light|dark
```

No build step and no dependencies. Serve over HTTP so the CSP `'self'` source and font loading behave as on a real origin.

## Shared

- **Demo engine** (`shared/demo-engine.js`): six fictional candidates on one requisition, in memory only. A move is checked in the API's order: offer-flow guard → approved-offer guard → state machine (`_ALLOWED_TRANSITIONS`). Refusals show the API's exact `422` detail. Accepted moves bump the version and produce the `candidate_case.stage_transitioned` audit entry and a CloudEvents 1.0 `candidate_case.stage_changed.v1` envelope. The rules are a hand-mirrored copy for the prototype only; stage 2 replaces them with the generated `rules.json` and its drift guard (AC14).
- **Keyboard:** every move is possible without a pointer (Case File: "Move" button opens a menu; Signal Path: focus a card, then a target lane button). A polite live region announces each result.
- **Privacy:** a `Content-Security-Policy` meta with `default-src 'self'; connect-src 'none'`, fonts self-hosted from `fonts/`, no analytics, no storage.
- **Fonts:** latin subset `woff2` from Fontsource 5.3.0, SIL Open Font License 1.1 (licence texts in `fonts/`).

## Concept A: The Case File

| | |
|---|---|
| **Idea** | The page is a dossier. Each hiring step is an entry in a case file; the demo is the open file. |
| **Wordmark** | "Talent*Flow*" in Instrument Serif, "Flow" in italic, followed by a boxed monospace file label "FILE NO. TF". |
| **Palette (light)** | paper `#f4efe6`, paper-2 `#ebe4d6`, ink `#1b1a17`, ink-2 `#57524a`, rule `#c9bfae`, stamp vermilion `#b8321b`, ok `#1f5c3a`, focus `#1d4ed8` |
| **Palette (dark)** | paper `#17150f`, paper-2 `#211e17`, ink `#ede6d8`, ink-2 `#b2a994`, rule `#4a4436`, stamp `#ff6f52`, ok `#7fd3a2`, focus `#93b4ff` |
| **Contrast** | Lowest text pair 4.73:1 (stamp on paper-2, light). All text ≥ 4.5:1, focus ≥ 3:1. |
| **Theme** | Follows `prefers-color-scheme`; a toggle overrides it. |
| **Type** | Instrument Serif 400 + italic (display, names, lede) and IBM Plex Mono 400/500 (system facts: versions, IDs, events, labels). Both OFL 1.1. |
| **Grid** | 12 columns from 960 px with wide `clamp(1.25rem, 5vw, 6rem)` margins. Hero headline spans columns 1–11; lede and CTAs in 4–9; margin note in 10–12. Demo: register 7 fr, case log 4 fr. Single column below 960 px. |
| **Motion** | Headline lines ink in (900 ms, staggered). A refused move presses a rotated "REFUSED" stamp onto the row (420 ms overshoot). Under `prefers-reduced-motion` both are removed and states change instantly. |
| **Voice** | Precise, documentary, slightly dry. "Every hire is a case. Every move leaves a record." / "Exhibit B — The open file." |
| **Risk** | Can read as "magazine". The register table, monospace facts and the event envelope in the margin keep it a product within the first screen. |

## Concept B: Signal Path

| | |
|---|---|
| **Idea** | The page is a systems schematic. A stage change is a signal; the demo traces its path through the server. |
| **Wordmark** | Lower-case "talentflow" in Hanken Grotesk 800, preceded by a small SVG glyph: a node, a path with one bend, and an amber end node. |
| **Palette (dark, default)** | bg `#0e1012`, panel `#15181b`, line `#2b3036`, line-2 `#3a4048`, text `#e8eaec`, muted `#9aa3ad`, signal amber `#f2b134`, fail `#ff7a6b`, focus `#7cc4ff` |
| **Palette (light)** | bg `#f4f5f2`, panel `#ffffff`, line `#d5d8d3`, line-2 `#b9bdb6`, text `#121416`, muted `#555c63`, signal `#8a4b00`, fail `#b42318`, focus `#0b5cad` |
| **Contrast** | Lowest text pair 6.01:1 (fail on bg, light). All text ≥ 4.5:1, focus ≥ 3:1. Amber was chosen over phosphor green: it holds contrast as a fill behind dark text (10.09:1) and in the light theme. |
| **Theme** | Dark by default (the schematic reads best on a dark field); a toggle switches to light. |
| **Type** | Hanken Grotesk 400/600/800 (display and text) and JetBrains Mono 400/500 (labels, coordinates, node names). Both OFL 1.1. |
| **Grid** | Visible 12-column engineering grid with lettered column coordinates A–L and hairline rules; numbered section callouts (01, 02) and node IDs (N1–N5). Hero: headline columns 1–9, lede and CTAs 1–5, spec strip 7–12. Demo: board 7 fr, request trace 5 fr. Lanes stack below 560 px. |
| **Motion** | On a move, the trace lights N1 → N5 in order (260 ms per node, path segments drawn with `scaleY`), then the event envelope arrives. A refused move stops at N2 with a short shake and the 422 panel. Under `prefers-reduced-motion` the end state appears at once with a static highlight. |
| **Voice** | Confident, technical, short sentences. "Move a candidate. Watch the system answer." |
| **Risk** | Dark technical pages are common among developer tools. The schematic is driven by real domain events and the coordinate grid is its own; the research board found no captured site using either. |

## Verification (2026-11-30)

- Playwright, Chromium, 390 × 844 and 1440 × 900, light and dark: 68 requests, **0 third-party**, 0 CSP violations, no cookies, `localStorage`/`sessionStorage` empty, no service worker.
- Reduced motion: 0 running animations on load and after a move, for both concepts.
- axe-core (WCAG 2.0/2.1/2.2 A + AA rules) at both widths and themes, after an interaction: 0 violations.
- `node contrast.mjs`: all 46 pairs pass.
- `check-layout.cjs`: `scrollWidth <= clientWidth` at 390 px for both concepts and both themes, on load, with the menu open, after an accepted move and after a refused move. The script fails on the first head of this PR (`7313523`): 477 px for Case File and 498 px for Signal Path.
