// Runs after `next build`: hashes each page's inline scripts into its CSP meta (AC20) and writes out/_headers (AC20b).
import { readdirSync, readFileSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { headersFile, injectCsp } from "./csp.mjs";

const OUT = fileURLToPath(new URL("../out", import.meta.url));

function* htmlFiles(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) yield* htmlFiles(full);
    else if (entry.name.endsWith(".html")) yield full;
  }
}

let pages = 0;
for (const file of htmlFiles(OUT)) {
  writeFileSync(file, injectCsp(readFileSync(file, "utf8")));
  pages += 1;
}
if (pages === 0) throw new Error("no HTML found in out/; did next build run?");
writeFileSync(path.join(OUT, "_headers"), headersFile());
console.log(`CSP meta added to ${pages} pages; wrote out/_headers`);
