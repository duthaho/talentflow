// Usage: NODE_PATH=<dir with playwright> node check-layout.cjs [prototypes-dir]
// Fails when either prototype scrolls horizontally at 390 px, before or after demo moves,
// or when ?theme= accepts a value other than light|dark.
const path = require("path");
const { chromium } = require("playwright");
const { serve } = require("./test-server.cjs");

const ROOT = path.resolve(process.argv[2] || __dirname);

const flows = {
  "case-file": [
    ["menu open", (p) => p.click(".row:nth-child(1) .move")],
    ["after accepted move", (p) => p.click('[role="menuitem"][data-to="screening"]')],
    ["after refused move", async (p) => {
      await p.click(".row:nth-child(2) .move");
      await p.click('[role="menuitem"][data-to="hired"]');
    }],
  ],
  "signal-path": [
    ["after accepted move", async (p) => {
      await p.click('[data-card="c0a8f1e2-0001-4f6b-8a10-000000000001"]');
      await p.click('[data-target="screening"]');
    }],
    ["after refused move", async (p) => {
      await p.click('[data-card="c0a8f1e2-0002-4f6b-8a10-000000000002"]');
      await p.click('[data-target="hired"]');
    }],
  ],
};

const measure = (p) => p.evaluate(() => {
  const d = document.documentElement;
  return { scrollWidth: d.scrollWidth, clientWidth: d.clientWidth };
});

(async () => {
  const server = await serve(ROOT);
  const base = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch(process.env.CHROMIUM ? { executablePath: process.env.CHROMIUM } : {});
  let failures = 0;
  const check = (ok, label) => {
    if (!ok) failures += 1;
    console.log(`${ok ? "PASS" : "FAIL"}  ${label}`);
  };

  for (const concept of Object.keys(flows)) {
    for (const theme of ["light", "dark"]) {
      const ctx = await browser.newContext({ viewport: { width: 390, height: 844 }, reducedMotion: "reduce" });
      const page = await ctx.newPage();
      await page.goto(`${base}/${concept}/index.html?theme=${theme}`, { waitUntil: "networkidle" });
      const steps = [["on load", async () => {}], ...flows[concept]];
      for (const [name, act] of steps) {
        await act(page);
        await page.waitForTimeout(100);
        const m = await measure(page);
        check(m.scrollWidth <= m.clientWidth, `${concept} 390 ${theme} ${name}: scrollWidth ${m.scrollWidth} <= clientWidth ${m.clientWidth}`);
      }
      await ctx.close();
    }

    const ctx = await browser.newContext();
    const page = await ctx.newPage();
    await page.goto(`${base}/${concept}/index.html?theme=sepia`, { waitUntil: "networkidle" });
    const theme = await page.evaluate(() => document.documentElement.dataset.theme);
    check(theme === undefined || theme === "light" || theme === "dark", `${concept} ?theme=sepia ignored (data-theme=${theme})`);
    await ctx.close();
  }

  await browser.close();
  server.close();
  process.exit(failures ? 1 : 0);
})();
