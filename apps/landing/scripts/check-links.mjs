// AC9 offline gate: the pinned commit is an ancestor of main and every manifest path exists in it.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const manifest = readFileSync(fileURLToPath(new URL("../src/content/patterns.ts", import.meta.url)), "utf8");
const commit = manifest.match(/PINNED_COMMIT = "([0-9a-f]{40})"/)?.[1];
const paths = [...manifest.matchAll(/(?:code|tests|path): "([^"]+)"/g)].map((m) => m[1]);
const base = process.argv[2] ?? process.env.LINK_CHECK_BASE ?? "origin/main";

const git = (...args) => execFileSync("git", args, { stdio: ["ignore", "pipe", "pipe"] });
const failures = [];
if (!commit) failures.push("PINNED_COMMIT is missing or not a 40-character SHA");
if (paths.length === 0) failures.push("the manifest lists no paths");
if (commit) {
  try {
    git("merge-base", "--is-ancestor", commit, base);
  } catch {
    failures.push(`${commit} is not an ancestor of ${base}`);
  }
  for (const path of new Set(paths)) {
    try {
      git("cat-file", "-e", `${commit}:${path}`);
    } catch {
      failures.push(`${path} does not exist at ${commit}`);
    }
  }
}
if (failures.length) {
  for (const failure of failures) console.error(`✗ ${failure}`);
  process.exit(1);
}
console.log(`✓ ${new Set(paths).size} paths exist at ${commit.slice(0, 12)}, an ancestor of ${base}`);
