// Post-deploy smoke check (AC20b, AC23a as replaced by C4, AC6, AC9). Reports only: it never fails the job,
// but every mismatch becomes a ::warning:: annotation and a line in the job summary.
import { createHash } from "node:crypto";
import { appendFileSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { HEADER_CSP, HTML_CACHE, PERMISSIONS_POLICY, STATIC_CACHE } from "./csp.mjs";

const BASE = (process.env.SMOKE_URL ?? "https://talentflow.duthaho.dev").replace(/\/$/, "");
const OUT = fileURLToPath(new URL("../out", import.meta.url));
const manifest = readFileSync(fileURLToPath(new URL("../src/content/patterns.ts", import.meta.url)), "utf8");
const results = [];
const check = (name, ok, detail = "") => results.push({ name, ok, detail });
const sha = (buf) => createHash("sha256").update(buf).digest("hex");

const COMMON = {
  "content-security-policy": HEADER_CSP,
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
  "cross-origin-opener-policy": "same-origin",
  "permissions-policy": PERMISSIONS_POLICY,
};

async function get(path) {
  const response = await fetch(`${BASE}${path}`, { redirect: "manual", headers: { "user-agent": "talentflow-landing-smoke" } });
  return { response, body: Buffer.from(await response.arrayBuffer()) };
}

function headerChecks(path, response, cache) {
  for (const [name, value] of Object.entries(COMMON)) {
    const got = response.headers.get(name);
    check(`${path} ${name}`, got === value, got ?? "missing");
  }
  const got = response.headers.get("cache-control");
  check(`${path} cache-control`, got === cache, got ?? "missing");
  check(`${path} no Speculation-Rules`, !response.headers.has("speculation-rules"), response.headers.get("speculation-rules") ?? "");
}

function bodyChecks(label, body, file) {
  const expected = readFileSync(`${OUT}/${file}`);
  check(`${label} body sha256 equals out/${file}`, sha(body) === sha(expected), `${sha(body).slice(0, 16)} vs ${sha(expected).slice(0, 16)}`);
  const text = body.toString("utf8");
  check(`${label} has no /cdn-cgi/`, !text.includes("/cdn-cgi/"));
  check(`${label} has no cloudflareinsights`, !text.includes("cloudflareinsights"));
}

try {
  const home = await get("/");
  check("/ status 200", home.response.status === 200, String(home.response.status));
  headerChecks("/", home.response, HTML_CACHE);
  bodyChecks("/", home.body, "index.html");

  const missing = await get("/smoke-check-missing-page/");
  check("unknown path status 404", missing.response.status === 404, String(missing.response.status));
  headerChecks("404", missing.response, HTML_CACHE);
  bodyChecks("404", missing.body, "404.html");

  const asset = home.body.toString("utf8").match(/\/_next\/static\/[^"]+\.js/)?.[0];
  if (asset) headerChecks(asset, (await get(asset)).response, STATIC_CACHE);
  else check("a /_next/static asset is referenced", false);
  headerChecks("/favicon.svg", (await get("/favicon.svg")).response, HTML_CACHE);
  check("/_headers is not served", (await get("/_headers")).response.status === 404);

  const commit = manifest.match(/PINNED_COMMIT = "([0-9a-f]{40})"/)[1];
  for (const path of new Set([...manifest.matchAll(/(?:code|tests|path): "([^"]+)"/g)].map((m) => m[1]))) {
    const status = (await fetch(`https://github.com/duthaho/talentflow/blob/${commit}/${path}`, { method: "HEAD" })).status;
    check(`AC9 link ${path}`, status === 200, String(status));
  }
} catch (error) {
  check("smoke check ran", false, String(error));
}

const failed = results.filter((r) => !r.ok);
for (const r of failed) console.log(`::warning title=Landing smoke check::${r.name} (${r.detail})`);
const summary = [
  `## Landing smoke check: ${failed.length ? `⚠️ ${failed.length} of ${results.length} checks differ` : `✅ all ${results.length} checks pass`}`,
  "",
  `Target: ${BASE}`,
  "",
  "| Check | Result | Detail |",
  "| --- | --- | --- |",
  ...results.map((r) => `| ${r.name} | ${r.ok ? "✅" : "⚠️"} | ${r.detail.replace(/\|/g, "\\|")} |`),
  "",
].join("\n");
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary);
console.log(summary);
