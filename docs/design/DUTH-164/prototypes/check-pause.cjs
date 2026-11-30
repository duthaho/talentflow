// Usage: NODE_PATH=<dir with playwright> node check-pause.cjs [prototypes-dir]
// Fails when the hero keeps changing after Pause: DOM, board card positions or any animation
// (in the page or inside the board iframe) moving while paused. Pauses land at several points,
// including in the middle of a card move, and Play must make the hero advance again.
const path = require("path");
const { chromium } = require("playwright");
const { serve } = require("./test-server.cjs");

const ROOT = path.resolve(process.argv[2] || __dirname);
const TOGGLE = { "case-file": "[data-journey-toggle]", "signal-path": "[data-hero-toggle]" };
// The last point of each list sits just before the sequence resets the board.
const PAUSE_AT = { "case-file": [900, 2300, 3100, 6400, 11800], "signal-path": [900, 2300, 3100, 6400, 18600] };
const HOLD = 4500;

const snapshot = (p) => p.evaluate(() => {
  const hero = document.querySelector(".hero");
  const frame = hero.querySelector("[data-journey-board] iframe, [data-hero-board] iframe");
  const doc = frame && frame.contentDocument;
  const anims = hero.getAnimations({ subtree: true }).concat(doc ? doc.getAnimations() : []);
  const board = doc
    ? [...doc.querySelectorAll("section[data-stage]")].map((s) => s.dataset.stage + ":" + [...s.querySelectorAll("li[data-candidate-id]")].map((li) => li.dataset.candidateId.slice(-2)).join(","))
    : [];
  return {
    dom: hero.innerHTML,
    board: board.join(" | "),
    anims: anims.map((a) => `${a.playState}@${Math.round(Number(a.currentTime) || 0)}`).join(" "),
    running: anims.filter((a) => a.playState === "running").length,
  };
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

  for (const concept of Object.keys(TOGGLE)) {
    for (const at of PAUSE_AT[concept]) {
      const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
      await page.goto(`${base}/${concept}/index.html`, { waitUntil: "networkidle" });
      await page.waitForTimeout(at);
      await page.click(TOGGLE[concept]);
      await page.waitForTimeout(50);
      const before = await snapshot(page);
      await page.waitForTimeout(HOLD);
      const after = await snapshot(page);
      const pressed = await page.getAttribute(TOGGLE[concept], "aria-pressed");
      check(pressed === "true", `${concept} paused at ${at} ms: toggle reports paused`);
      check(after.running === 0, `${concept} paused at ${at} ms: no running animation (${after.running})`);
      check(before.board === after.board, `${concept} paused at ${at} ms: board unchanged for ${HOLD} ms`);
      check(before.dom === after.dom, `${concept} paused at ${at} ms: hero DOM unchanged for ${HOLD} ms`);
      check(before.anims === after.anims, `${concept} paused at ${at} ms: animation clocks frozen`);
      await page.click(TOGGLE[concept]);
      await page.waitForTimeout(3000);
      const resumed = await snapshot(page);
      check(resumed.dom !== after.dom || resumed.board !== after.board, `${concept} paused at ${at} ms: Play resumes the sequence`);
      await page.close();
    }
  }

  await browser.close();
  server.close();
  process.exit(failures ? 1 : 0);
})();
