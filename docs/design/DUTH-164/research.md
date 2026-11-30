# DUTH-164 research board: landing pages in the category

Stage-1 deliverable for DUTH-166 (AC1 of `docs/specs/DUTH-164.md`).

## Method

- **Captured:** 2026-11-30, between 02:25 and 02:28 UTC.
- **How:** headless Chromium (Playwright), logged out, no extensions. Each site was captured at 1440 × 900 (fold and full page) and 390 × 844 (fold). Cookie and chat overlays were left in place when no "reject" or "close" control was found, because a first-time visitor sees them too.
- **What was recorded per site:** the screenshots plus the computed font, size and colour of the `h1`, the CTA texts, the number of running CSS/Web animations, and the presence of `<video>`, `<canvas>`, Lottie, GSAP, Lenis, Framer or Webflow.
- **Where the captures are:** attached to DUTH-166 as `research-captures.zip` (36 images in round 1, plus 15 in round 2). They are third-party screenshots, so they are **not** in this repo.
- **Limits:** one visit, one region (Stripe served its `/au` locale), above-the-fold focus. Scroll behaviour and motion were judged from the fold, the animation count and the full-page capture, not from a recording. Homepages change often, so treat this as a dated snapshot.

## HR / ATS homepages

| # | Site | Hero structure | CTA | Proof device | Type | Motion | What it does well |
|---|---|---|---|---|---|---|---|
| 1 | [Greenhouse](https://www.greenhouse.com/) | Split hero on dark green: two-word headline "Hiring. Orchestrated." left, large fingerprint/leaf illustration right | "Request a demo" (filled) + "Explore the ecosystem" (text link) | "Thousands of employers and millions of job seekers" in the lede | Custom serif display (Arizona Flare, 100 px) over a geometric sans | GSAP + Webflow; 1 running animation at the fold; chat pop-up | The shortest headline in the set, and a real serif with character. One primary and one quiet secondary CTA. |
| 2 | [Lever](https://www.lever.co/) | Centred: "AI-powered" pill, two-line headline with one accent word, two pill buttons, stat row below | "See Pricing" + "Get a Demo" (two equal pills) | Three big stats ("75 % faster interview scheduling", "4x more qualified applicants") | Onest, 72 px, heavy | 21 running animations; cookie wall and gift-card chat pop-up cover a third of the fold | The headline has a voice ("doesn't hijack your week"). Undermined by the overlays. |
| 3 | [Ashby](https://www.ashbyhq.com/) | Centred: announcement pill, headline, two-line sub, email field + button, then a two-row logo wall | "Get in Touch" with an email field (gated) | 18-logo wall right under the CTA | TT Norms Pro, 72 px | None running at the fold | Confident short headline; restrained palette. The product tabs (ATS, Scheduling, CRM…) below the logos lead into real UI. |
| 4 | [Workable](https://www.workable.com/) | Split: eyebrow, two-line headline, paragraph, two CTAs left; candidate-profile UI card with a glossy app icon on a blurred gradient right | "Request a demo" (filled) + "Start a free trial" (text) | Product UI card showing an "AI Agent" timeline | Proxima Nova, 72 px | 1 running animation; promo bar on top | The UI card shows a timeline with "Moved to Assessment by AI Agent", which is close to our audit-trail idea. Done as a floating screenshot on a gradient, though. |
| 5 | [Teamtailor](https://www.teamtailor.com/en-us/) | Full-bleed video still (two people, a laptop) with a small headline bottom-left and a two-line sub bottom-right; logo wall below | "Book a demo" (top bar only) | Logo wall (9 consumer brands) | Archivo, 48 px, light weight | 3 videos, 9 canvases | The most editorial of the ATS set: lots of air, small type, one image. The image is stock-like and says nothing about the product. |
| 6 | [SmartRecruiters](https://www.smartrecruiters.com/) | Split on navy: announcement pill, three-line headline with one italic accent, sub, two CTAs left; cluster of floating dashboard cards right; logo wall below; AI chat panel takes the right 30 % | "Explore the benefits" + "See how it works" | "Trusted by these industry leaders" logo row | "72" (SAP), 55 px | GSAP, 1 video, 1 canvas | Shows several product surfaces at once. It is also the clearest case of the "floating UI cards" composition. |
| 7 | [Recruitee](https://recruitee.com/) | Centred on a purple gradient: eyebrow, three-line headline, sub, two pill CTAs with captions under each, product screenshot in a browser frame peeking from the bottom | "Get a demo" + "Try for free" | Captions "Personalized 30 min software demo" and "No credit card required" | PP Neue Montreal, 56 px | 1 running animation | CTA captions answer the visitor's next question. The headline ("hire smarter and faster") fits any competitor. |
| 8 | [BambooHR](https://www.bamboohr.com/) | Centred on dark green: star rating, two-line serif headline with green accent line, sub, row of 7 icon tiles, one CTA, then a fan of UI cards | "Get My Free Demo" (plus "Get a Demo" in the nav and a phone number) | "4.6 (3,400+ reviews)" above the headline; "30,000 businesses" below | Fields (serif), 56 px | 1 running animation | Serif display gives warmth. The icon-tile row is a pure feature list. |

## Developer-tool / infrastructure homepages

| # | Site | Hero structure | CTA | Proof device | Type | Motion | What it does well |
|---|---|---|---|---|---|---|---|
| 9 | [Linear](https://linear.app/) | Left-aligned two-line headline on near-black, one-line sub, then a full-width, un-tilted product UI (issue view with activity log and an agent panel) | "Sign up" (nav only); no hero button | The product itself, at real size | Inter Variable 510, 64 px; Berkeley Mono for code | 82 running animations (a dot-grid pulse further down) | Real UI at 1:1 instead of a tilted mock. The activity log ("Triage Intelligence added the labels…") is an audit trail used as a selling point. |
| 10 | [Stripe](https://stripe.com/au) | Left-aligned headline whose second half is muted, two CTAs, a signature colour ribbon bleeding off the right edge, logo marquee below | "Get started" + "Sign up with Google" | Live counter "Global GDP running on Stripe: 1.758…%" and logo marquee | Söhne, 48 px | 2 canvases (the ribbon), 12 animations; sales chat pop-up | The live counter is a proof device that is also data. The ribbon is their own; copying any gradient ribbon reads as Stripe. |
| 11 | [PlanetScale](https://planetscale.com/) | No display headline: a 16 px bold monospace line, two monospace paragraphs with inline links, then a hard-ruled grid of customer logos | "View sandbox" (outlined) + "Get in touch" (filled orange) | Logo grid ("powers Tier 0 databases at") | System monospace throughout, 16 px | None | Reads like a README. Proof the category can drop the giant headline completely. Hairline-ruled grid, square corners. |
| 12 | [Tailscale](https://tailscale.com/) | Centred one-line headline with a dry, specific claim, two-line sub, one filled button + text link, then a 5-tab use-case row | "Start connecting devices" + "Contact sales" | "60,000 businesses" further down | Inter, 64 px | 2 running animations; cookie consent covers the lower fold | The headline ("Maybe don't put it on the public internet.") is a point of view only this product can say. |

## What this tells us

- **Primary CTA:** 8 of 8 ATS homepages lead with "Request / Book / Get a demo" or "Get in touch", a sales conversation. None lets you touch the product without a form. A runnable demo in the page is the clearest gap in the category.
- **Headline:** 4 of 8 ATS headlines fit any competitor (Recruitee, SmartRecruiters, BambooHR, Workable's eyebrow "a talent management platform for an agentic world"). The memorable ones are short and opinionated (Greenhouse, Ashby, Tailscale, Lever's "doesn't hijack your week").
- **AI as the lead claim:** 6 of 12 put "AI" in the hero or in an announcement pill above it (Lever, Ashby, Workable, SmartRecruiters, Recruitee, BambooHR). TalentFlow has no AI feature, and saying so plainly is itself distinctive.
- **Proof:** logo walls or customer counts on 9 of 12. TalentFlow has none, and must not fake them.
- **Composition:** floating UI cards or a framed screenshot on a gradient on 5 of 8 ATS sites (Workable, SmartRecruiters, Recruitee, BambooHR, partly Ashby). Linear shows real UI at 1:1 without tilt, and that is the reference for "real product" sections.
- **Overlays:** 5 of 12 cover part of the fold with a chat widget or cookie wall at first load (Greenhouse, Lever, SmartRecruiters, Stripe, Tailscale). A static page with no cookies has nothing to ask.
- **Serif display:** only Greenhouse and BambooHR use a serif headline. Both pair it with saturated green and illustration or tiles. A serif on paper with document structure ("The Case File") is not used by anyone in the set.
- **Schematic / systems diagram:** none of the 12 shows how the product works inside. Dark developer sites (Linear) show the UI, not the architecture. "Signal Path" does not resemble any captured site, but its dark field + monospace labels sits near Linear's look; the schematic and the grid coordinates are what keep it apart.

## Patterns to avoid: confirmed and corrected

The spec's table (`docs/specs/DUTH-164.md`, "Patterns to avoid") checked against the board:

| Pattern from the spec | Verdict | Evidence |
|---|---|---|
| Headline that fits any competitor | **Confirmed** | Recruitee, SmartRecruiters, BambooHR |
| "Book a demo" as the only door | **Confirmed**, stronger than stated | All 8 ATS sites; Ashby gates it behind an email field |
| Product screenshot tilted / framed, floating on a gradient | **Confirmed**, refined | The 2026 version is *floating UI cards* rather than a tilted laptop: Workable, SmartRecruiters, BambooHR; framed screenshot on Recruitee |
| Purple/blue mesh gradient, glassmorphism | **Confirmed** | Recruitee (purple), Stripe (ribbon), Workable's blurred card backdrop |
| Logo wall, "Trusted by 10,000+" | **Confirmed** | Ashby, Teamtailor, SmartRecruiters, Stripe, PlanetScale; counts on BambooHR, Tailscale, Greenhouse |
| Three-column icon grid / generic bento | **Confirmed** | BambooHR (7 icon tiles in the hero), Tailscale (5-up use-case row) |
| Stock photos of people; 3D blobs | **Confirmed**, partly | Teamtailor's hero image; Workable's avatar photo. No 3D blobs on the board; Greenhouse uses a flat illustration instead |
| Testimonial carousel, G2 badges, pricing table | **Confirmed**, partly | BambooHR star rating above the headline; Lever puts "See Pricing" as a hero CTA. Carousels are below the fold and were not checked |
| Scroll-jacking, heavy parallax, autoplay video | **Not verified at the fold** | Autoplay media on Teamtailor (3 videos) and SmartRecruiters; Linear runs 82 animations. Scroll-jacking was not tested. Keep the rule as a precaution |
| Several equal CTAs in the hero | **Confirmed** | Lever and Recruitee (two equal pills); Stripe ("Get started" + "Sign up with Google") |

**Additions** to the table for stage 2:

| Pattern | Why it reads as generic | What we do instead |
|---|---|---|
| "AI-powered" announcement pill above the headline | Six of twelve do it; it dates the page and TalentFlow has no AI feature | No announcement pill. The eyebrow states facts ("multi-tenant · runs locally") |
| Chat widget or cookie wall on first load | Covers the fold before the visitor reads anything | No cookies, no chat, nothing to consent to; the footer says so |
| One accent-coloured word in the headline | Lever, SmartRecruiters, BambooHR, Workable all do it | Allowed only when the accent means something (Case File: the stamp colour marks "a record", the same colour as state changes) |

## Round 2: sites with strong visuals and motion (captured 2026-11-30)

duthaho rejected the round-1 prototypes as too plain and pointed at talentflow.one as an example of image-rich, animated pages. This round looks at visual density and motion technique. Each row records what we take and what we deliberately leave out.

| # | Site | What the page does | Motion (recorded) | We take | We avoid |
|---|---|---|---|---|---|
| 15 | [talentflow.one](https://www.talentflow.one/) | Centred hero ("Recruitment Flow, Perfected by AI"), star rating, "10,000+" claim; a big grid of product-UI cards (CV analysis, pipeline, AI scoring, activity timeline); security, testimonials, pricing, FAQ | 5 running animations, 1 canvas; pulsing badges | **Visual density**: the product's own UI rebuilt as many small visual cards, so every section has something to look at | The "AI" headline and badge, the "10k+ / 90 % faster" claims tied to customers, real-sounding testimonials, pricing, and its layout |
| 16 | [Raycast](https://www.raycast.com/) | Dark full-bleed hero with an abstract red light sculpture behind a centred headline; one download CTA | 41 animations, 1 canvas; fade-up reveals and blinking cursors further down | **One signature visual with a strong colour** that owns the first screen; restraint around it | Abstract art with no product meaning. Our hero visual must be the product or its architecture |
| 17 | [Rive](https://rive.app/) | Phones with animated case studies in 3D on a green field; a "now playing" carousel with progress ticks | 12 animations, 31 canvases, 10 videos | **A self-running story with visible progress** (01 / 09) and real work as the hero | Autoplay video carousels and device mock-ups; our story runs on live DOM and can be paused |
| 18 | [Resend](https://resend.com/) | Serif display ("Email for developers") on near-black, a rendered 3D cube catching light on the right | 8 animations, 5 videos, 1 canvas | **Serif display on a technical product**, with lots of air: proof that Concept A's serif can read as software | Pre-rendered 3D video as decoration |
| 19 | [Framer](https://www.framer.com/) | Left-aligned headline, then a full-width live product canvas (editor plus agent panel) with glowing layout outlines | 7 animations, 1 video | **The product UI as the hero visual**, at real size and partly live; outlines that explain structure | The cookie dialog on first load; an AI agent as the lead message |

**What changed in our direction:**

- **Every section gets a visual, and the product is the material.** Both concepts now build their visuals from real `web/` screens: snapshots of the real DOM and CSS, cropped, layered and magnified. One concept puts them on a desk (Case File); the other stacks them as layers of the system (Signal Path).
- **Motion tells the product's story.** The hero animations move a real board card through real stages and show the consequences: an audit record and a hire seal in A, rules, record and delivery lighting up in B. That is the Rive lesson (a self-running story) without video, and with a Pause control.
- **Illustrative figures and fictional testimonials are allowed** (duthaho, 2026-11-30), labelled as such. Real company logos and quotes from real people remain out.

## Consequences for the two concepts

- Both concepts keep one primary CTA ("Try the demo") that scrolls to a working demo, with "View the source" as a quiet text link. No form, no pill.
- **The Case File** borrows nothing from Greenhouse or BambooHR beyond "a serif can be the display face": no illustration, no green, no tiles. Its structure (docket line, exhibit label, margin notes, register table) comes from documents, not websites.
- **Signal Path** must stay clear of Linear's dot-grid and gradient glow. In round 2 its hero does use the product UI, as the top layer of an exploded architecture stack rather than a flat screenshot, so the tilt explains something. Its identity is the amber signal travelling through the layers, driven by real domain events.
