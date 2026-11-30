// Usage: NODE_PATH=web/node_modules node docs/design/DUTH-164/capture/snapshot-ui.cjs
// Renders real web/ screens with fictional fixture data and freezes them as script-free HTML in
// prototypes/ui/, so the prototypes show the product's actual DOM and CSS instead of screenshots.
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");

const REPO = path.resolve(__dirname, "../../../..");
const WEB = path.join(REPO, "web");
const ROUTE = path.join(WEB, "src/app/capture-harness/[screen]");
const OUT = path.resolve(__dirname, "../prototypes/ui");
const PORT = 3166;
const SCREENS = { board: 1600, candidate: 1440, offers: 1440, reports: 1440 };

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

(async () => {
  fs.mkdirSync(ROUTE, { recursive: true });
  for (const f of ["page.tsx", "fixtures.tsx"]) fs.copyFileSync(path.join(__dirname, "harness", f), path.join(ROUTE, f));
  const dev = spawn("npx", ["next", "dev", "-p", String(PORT), "-H", "127.0.0.1"], { cwd: WEB, stdio: "ignore", detached: true });
  const base = `http://127.0.0.1:${PORT}/capture-harness`;
  let exited = false;
  dev.on("exit", () => (exited = true));
  try {
    await new Promise((r) => setTimeout(r, 3000));
    if (exited) throw new Error(`next dev exited; is port ${PORT} free?`);
    await waitFor(`${base}/reports`, 120000);
    const licence = path.join(OUT, "fonts/OFL-geist.txt");
    const keep = fs.existsSync(licence) ? fs.readFileSync(licence) : null;
    fs.rmSync(OUT, { recursive: true, force: true });
    fs.mkdirSync(path.join(OUT, "fonts"), { recursive: true });
    if (keep) fs.writeFileSync(licence, keep);
    const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
    let css = null;
    const fonts = new Set();
    let ruleCount = 0;
    const inlineRules = new Map();
    for (const [screen, width] of Object.entries(SCREENS)) {
      for (const theme of ["light", "dark"]) {
        const page = await browser.newPage({ viewport: { width, height: 1000 }, timezoneId: "UTC" });
        await page.goto(`${base}/${screen}`, { waitUntil: "networkidle" });
        await page.waitForFunction(() => document.querySelectorAll('[aria-busy="true"]').length === 0, null, { timeout: 20000 });
        await page.waitForTimeout(500);
        const snap = await page.evaluate((dark) => {
          const rules = [];
          for (const sheet of document.styleSheets) {
            try {
              // Next dev overlay fonts point at a dev-only route; the snapshots never use them.
              for (const rule of sheet.cssRules) if (!rule.cssText.includes("/__nextjs_font/")) rules.push(rule.cssText);
            } catch {}
          }
          const doc = document.documentElement.cloneNode(true);
          doc.querySelectorAll("script, noscript, link, style, nextjs-portal, next-route-announcer, [data-sonner-toaster], section[aria-label^='Notifications']").forEach((n) => n.remove());
          const styled = [];
          doc.querySelectorAll("*").forEach((el) => {
            for (const attr of [...el.attributes]) if (attr.name.startsWith("on")) el.removeAttribute(attr.name);
            if (el.hasAttribute("style")) {
              styled.push([el, el.getAttribute("style")]);
              el.removeAttribute("style");
            }
            if (el.matches("a, button, input, select, textarea, [tabindex]")) el.setAttribute("tabindex", "-1");
          });
          if (dark) doc.classList.add("dark");
          return {
            css: rules.join("\n"),
            styled: styled.map(([el, style]) => {
              const id = `s${Math.random().toString(36).slice(2, 9)}`;
              el.setAttribute("data-s", id);
              return [id, style];
            }),
            htmlClass: doc.className,
            body: doc.querySelector("body").outerHTML,
          };
        }, theme === "dark");
        css ??= snap.css;
        for (const [, style] of snap.styled) if (!inlineRules.has(style)) inlineRules.set(style, `x${(ruleCount += 1)}`);
        let body = snap.body;
        for (const [id, style] of snap.styled) body = body.replace(`data-s="${id}"`, `data-x="${inlineRules.get(style)}"`);
        const html = `<!doctype html>
<html lang="en" class="${snap.htmlClass}">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'self'; font-src 'self'">
<meta name="robots" content="noindex">
<title>TalentFlow ${screen} (fictional fixture data)</title>
<link rel="stylesheet" href="ui.css">
</head>
${body}
</html>
`;
        fs.writeFileSync(path.join(OUT, `${screen}-${theme}.html`), html);
        console.log("snapshot", screen, theme, `${(html.length / 1024).toFixed(0)} KB`);
        await page.close();
      }
    }
    css = css.replace(/url\((["']?)(?:\/_next\/static|\.\.)\/media\/([^"')]+)\1\)/g, (_m, _q, file) => {
      fonts.add(file);
      return `url("fonts/${file}")`;
    });
    const extra = [...inlineRules].map(([style, cls]) => `[data-x="${cls}"]{${style}}`).join("\n");
    const page = await browser.newPage();
    for (const file of fonts) {
      const res = await page.request.get(`http://127.0.0.1:${PORT}/_next/static/media/${file}`);
      fs.writeFileSync(path.join(OUT, "fonts", file), await res.body());
    }
    fs.writeFileSync(path.join(OUT, "ui.css"), `${css}\n${extra}\nhtml,body{overflow:hidden}\n`);
    console.log("css", `${(fs.statSync(path.join(OUT, "ui.css")).size / 1024).toFixed(0)} KB`, "fonts", fonts.size);
    await browser.close();
  } finally {
    try {
      process.kill(-dev.pid);
    } catch {}
    fs.rmSync(path.join(WEB, "src/app/capture-harness"), { recursive: true, force: true });
  }
})().catch((error) => {
  console.error(error);
  process.exit(1);
});
