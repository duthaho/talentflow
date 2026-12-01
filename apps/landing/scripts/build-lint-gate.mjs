// AC3: proves `npm run build` fails on an ESLint error. Adds a probe that breaks an AC27 rule, runs the build,
// and expects a non-zero exit. The probe is always removed.
import { spawnSync } from "node:child_process";
import { rmSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("..", import.meta.url));
const probe = fileURLToPath(new URL("../src/components/LintGateProbe.tsx", import.meta.url));
writeFileSync(probe, 'export function lintGateProbe() {\n  return fetch("/probe");\n}\n');
let status;
try {
  status = spawnSync("npm", ["run", "build"], { cwd: root, stdio: "inherit" }).status;
} finally {
  rmSync(probe, { force: true });
}
if (status === 0) {
  console.error("✗ npm run build succeeded with an ESLint error in the source (AC3)");
  process.exit(1);
}
console.log(`✓ npm run build exits ${status} when the source has an ESLint error`);
