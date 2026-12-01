// AC25: captures the product screens and the OG image from TalentFlow's real web/ components,
// rendered by the DUTH-164 capture harness with a fixed set of fictional people only.
// Usage (from apps/landing, with web/node_modules installed): npm run capture
import { spawn, execFileSync } from "node:child_process";
import { cpSync, existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { chromium } from "@playwright/test";

import { assertFictional, stripPng } from "./capture-guard.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const LANDING = path.resolve(HERE, "..");
const REPO = path.resolve(LANDING, "../..");
const WEB = path.join(REPO, "web");
const HARNESS = path.join(REPO, "docs/design/DUTH-164/capture/harness");
const ROUTE = path.join(WEB, "src/app/capture-harness/[screen]");
const OUT = path.join(LANDING, "public/screens");
const MANIFEST = path.join(LANDING, "src/content/screens.json");
const PORT = 3166;
const BASE = `http://127.0.0.1:${PORT}/capture-harness`;
const LENA = "c0a8f1e2-0003-4f6b-8a10-000000000003";
const JOURNEY = ["applied", "screening", "interviewing", "offer_pending_approval", "offer_approved"];

// Crops of each screen, in CSS pixels of the captured viewport.
const SHOTS = [
  { name: "board-hero", screen: "board", width: 1600, clip: { x: 262, y: 226, width: 1338, height: 330 }, hideLena: true },
  { name: "candidate-hero", screen: "candidate", width: 1440, clip: { x: 260, y: 70, width: 1180, height: 760 } },
  { name: "audit-loupe", screen: "candidate", width: 1440, clip: { x: 965, y: 350, width: 300, height: 300 } },
  { name: "board", screen: "board", width: 1600, clip: { x: 262, y: 70, width: 1338, height: 470 } },
  { name: "candidate", screen: "candidate", width: 1440, clip: { x: 256, y: 60, width: 1184, height: 760 } },
  { name: "offers", screen: "offers", width: 1440, clip: { x: 1015, y: 0, width: 425, height: 720 } },
  { name: "reports", screen: "reports", width: 1440, clip: { x: 256, y: 60, width: 1184, height: 760 } },
];

async function waitFor(url, ms) {
  const end = Date.now() + ms;
  while (Date.now() < end) {
    try {
      if ((await fetch(url)).ok) return;
    } catch {}
    await new Promise((r) => setTimeout(r, 1000));
  }
  throw new Error(`${url} did not come up`);
}

async function toWebp(page, png, scale, quality) {
  // Re-encoding through a canvas drops every metadata chunk the PNG might carry.
  const b64 = await page.evaluate(
    async ([data, s, q]) => {
      const img = new Image();
      img.src = `data:image/png;base64,${data}`;
      await img.decode();
      const canvas = document.createElement("canvas");
      canvas.width = Math.round(img.naturalWidth * s);
      canvas.height = Math.round(img.naturalHeight * s);
      const ctx = canvas.getContext("2d");
      ctx.imageSmoothingQuality = "high";
      ctx.drawImage(img, 0, 0, canvas.width, canvas.height);
      return canvas.toDataURL("image/webp", q).split(",")[1];
    },
    [png.toString("base64"), scale, quality],
  );
  return Buffer.from(b64, "base64");
}

async function journeySlots(page, clip) {
  return page.evaluate(
    ([lena, stages, c]) => {
      const card = document.querySelector(`li[data-candidate-id="${lena}"]`).getBoundingClientRect();
      const slots = {};
      for (const stage of stages) {
        const list = document.querySelector(`section[data-stage="${stage}"] ul`);
        const items = [...list.querySelectorAll("li[data-candidate-id]")].filter((li) => li.dataset.candidateId !== lena);
        const box = list.getBoundingClientRect();
        const column = list.closest("section").getBoundingClientRect();
        const end = items.length ? items[items.length - 1].getBoundingClientRect().bottom + 8 : box.top;
        const y = (v) => (v - c.y) / c.height;
        slots[stage] = { x: (box.left - c.x) / c.width, top: y(box.top), end: y(end), bottom: y(column.bottom) };
      }
      return { card: { w: card.width / c.width, h: card.height / c.height }, slots };
    },
    [LENA, JOURNEY, clip],
  );
}

async function captureScreens(browser) {
  const manifest = { commit: execFileSync("git", ["rev-parse", "HEAD"], { cwd: REPO }).toString().trim(), screens: {}, journey: null };
  for (const theme of ["light", "dark"]) {
    for (const shot of SHOTS) {
      const page = await browser.newPage({ viewport: { width: shot.width, height: 1000 }, deviceScaleFactor: 2, timezoneId: "UTC", colorScheme: theme });
      await page.goto(`${BASE}/${shot.screen}`, { waitUntil: "networkidle" });
      await page.waitForFunction(() => document.querySelectorAll('[aria-busy="true"]').length === 0, null, { timeout: 20000 });
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      await page.waitForTimeout(400);
      assertFictional(
        await page.evaluate(() => ({
          text: document.body.innerText,
          cards: [...document.querySelectorAll("[data-candidate-id]")].map((el) => ({ id: el.getAttribute("data-candidate-id"), text: el.textContent })),
        })),
        shot.screen,
      );
      if (shot.hideLena) {
        if (theme === "light") manifest.journey = await journeySlots(page, shot.clip);
        const card = page.locator(`li[data-candidate-id="${LENA}"]`);
        const cardPng = await card.screenshot({ animations: "disabled" });
        writeFileSync(path.join(OUT, `lena-card-${theme}.webp`), await toWebp(page, cardPng, 1, 0.85));
        await card.evaluate((li) => (li.style.visibility = "hidden"));
      }
      const png = await page.screenshot({ clip: shot.clip, animations: "disabled" });
      for (const [suffix, scale] of [["2x", 1], ["1x", 0.5]]) {
        writeFileSync(path.join(OUT, `${shot.name}-${theme}-${suffix}.webp`), await toWebp(page, png, scale, 0.8));
      }
      manifest.screens[shot.name] = { width: shot.clip.width, height: shot.clip.height };
      console.log("captured", shot.name, theme);
      await page.close();
    }
  }
  return manifest;
}

async function captureOg(browser) {
  const font = (file) => readFileSync(path.join(LANDING, "public/fonts", file)).toString("base64");
  const board = readFileSync(path.join(OUT, "board-light-2x.webp")).toString("base64");
  const page = await browser.newPage({ viewport: { width: 1200, height: 630 }, deviceScaleFactor: 1 });
  await page.setContent(`<!doctype html><html><head><style>
    @font-face{font-family:S;src:url(data:font/woff2;base64,${font("instrument-serif-latin-400-normal.woff2")})}
    @font-face{font-family:S;font-style:italic;src:url(data:font/woff2;base64,${font("instrument-serif-latin-400-italic.woff2")})}
    @font-face{font-family:H;font-weight:600;src:url(data:font/woff2;base64,${font("hanken-grotesk-latin-600-normal.woff2")})}
    body{margin:0;width:1200px;height:630px;background:#f3eee4;color:#1b1a17;font-family:H;overflow:hidden;position:relative}
    .copy{position:absolute;left:72px;top:72px;width:560px}
    .mark{display:flex;align-items:center;gap:12px;font:400 40px S}.mark em{color:#a3290f}
    svg{width:44px;height:44px;fill:none;stroke:#a3290f;stroke-width:2}
    h1{font:400 88px/0.95 S;letter-spacing:-.02em;margin:56px 0 0}h1 em{color:#a3290f;display:block;font-size:.74em;margin-top:.12em}
    p{font-size:24px;color:#57524a;margin:28px 0 0}
    .sheet{position:absolute;right:-120px;top:120px;width:620px;padding:10px;background:#f3eee4;border:1px solid #c9bfae;box-shadow:0 18px 40px -18px rgba(60,40,10,.45);transform:rotate(1.5deg)}
    .sheet img{display:block;width:100%}.folder{position:absolute;right:-60px;top:90px;width:640px;height:420px;background:#e7d4a6;transform:rotate(-2deg)}
  </style></head><body>
    <div class="folder"></div><div class="sheet"><img src="data:image/webp;base64,${board}" alt=""></div>
    <div class="copy"><div class="mark"><svg viewBox="0 0 40 40"><circle cx="20" cy="20" r="18"/><circle cx="20" cy="20" r="13.5"/><path d="M13 21.5l4.5 4.5L27.5 15" stroke-width="3"/></svg><span>Talent<em>Flow</em></span></div>
    <h1>Every hire tells a story.<em>We keep the record.</em></h1>
    <p>A hiring workflow you can run, read and test.</p></div>
  </body></html>`);
  await page.waitForTimeout(300);
  const png = await page.screenshot({ type: "png" });
  writeFileSync(path.join(LANDING, "public/og.png"), stripPng(png));
  await page.close();
}

(async () => {
  if (!existsSync(path.join(WEB, "node_modules/next"))) throw new Error("Install web/ dependencies first (npm ci in web/)");
  mkdirSync(ROUTE, { recursive: true });
  for (const f of ["page.tsx", "fixtures.tsx"]) cpSync(path.join(HARNESS, f), path.join(ROUTE, f));
  const dev = spawn(path.join(WEB, "node_modules/.bin/next"), ["dev", "-p", String(PORT), "-H", "127.0.0.1"], { cwd: WEB, stdio: "ignore", detached: true });
  let exited = false;
  dev.on("exit", () => (exited = true));
  try {
    await new Promise((r) => setTimeout(r, 3000));
    if (exited) throw new Error(`next dev exited; is port ${PORT} free?`);
    for (const screen of new Set(SHOTS.map((s) => s.screen))) await waitFor(`${BASE}/${screen}`, 180000);
    rmSync(OUT, { recursive: true, force: true });
    mkdirSync(OUT, { recursive: true });
    const browser = await chromium.launch();
    try {
      const manifest = await captureScreens(browser);
      writeFileSync(MANIFEST, `${JSON.stringify(manifest, null, 2)}\n`);
      await captureOg(browser);
    } finally {
      await browser.close();
    }
    console.log("done; record the capture commit from src/content/screens.json in the PR");
  } finally {
    try {
      process.kill(-dev.pid);
    } catch {}
    rmSync(path.join(WEB, "src/app/capture-harness"), { recursive: true, force: true });
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
