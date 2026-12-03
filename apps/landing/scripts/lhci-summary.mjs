// Writes the Lighthouse medians (AC15/AC16) to the job summary so the runner's real numbers are on record.
import { appendFileSync, readFileSync } from "node:fs";

const manifest = JSON.parse(readFileSync(".lighthouseci/manifest.json", "utf8"));
const median = (values) => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];
const rows = [];
for (const url of [...new Set(manifest.map((run) => run.url))]) {
  const runs = manifest.filter((run) => run.url === url).map((run) => JSON.parse(readFileSync(run.jsonPath, "utf8")));
  const score = (id) => median(runs.map((r) => r.categories[id].score * 100)).toFixed(0);
  const audit = (id) => median(runs.map((r) => r.audits[id].numericValue));
  rows.push(
    `| ${new URL(url).pathname} | ${score("performance")} | ${score("accessibility")} | ${score("best-practices")} | ${score("seo")} | ` +
      `${(audit("largest-contentful-paint") / 1000).toFixed(2)} s | ${audit("cumulative-layout-shift").toFixed(3)} | ${audit("total-blocking-time").toFixed(0)} ms |`,
  );
}
const summary = [
  `## Lighthouse (mobile, median of ${manifest.length / new Set(manifest.map((r) => r.url)).size} runs)`,
  "",
  "| Page | Perf | A11y | BP | SEO | LCP | CLS | TBT |",
  "| --- | --- | --- | --- | --- | --- | --- | --- |",
  ...rows,
  "",
].join("\n");
if (process.env.GITHUB_STEP_SUMMARY) appendFileSync(process.env.GITHUB_STEP_SUMMARY, summary);
console.log(summary);
