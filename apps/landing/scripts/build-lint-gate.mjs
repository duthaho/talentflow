// AC3: proves `npm run build` fails on an ESLint error. Adds a probe that breaks an AC27 rule, runs the build,
// and expects a non-zero exit caused by ESLint flagging that probe. The probe is always removed.
import { spawnSync } from "node:child_process";
import { rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const probe = fileURLToPath(new URL("../src/components/LintGateProbe.tsx", import.meta.url));
writeFileSync(probe, 'export function lintGateProbe() {\n  return fetch("/probe");\n}\n');
let result;
try {
  result = spawnSync("npm", ["run", "build"], { cwd: root, encoding: "utf8" });
} finally {
  rmSync(probe, { force: true });
}
const output = `${result.stdout}${result.stderr}`;
process.stdout.write(output);
const failures = [];
if (result.status === 0) failures.push("npm run build succeeded with an ESLint error in the source");
if (!output.includes("LintGateProbe.tsx")) failures.push("the build output does not name the probe file");
if (!output.includes("no-restricted-globals")) failures.push("the build output does not name the AC27 ESLint rule");
if (failures.length) {
  for (const failure of failures) console.error(`✗ ${failure} (AC3)`);
  process.exit(1);
}
console.log(`✓ npm run build exits ${result.status} on the probe's no-restricted-globals error`);
