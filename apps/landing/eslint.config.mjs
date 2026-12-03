import { defineConfig, globalIgnores } from "eslint/config";
import nextVitals from "eslint-config-next/core-web-vitals";
import nextTs from "eslint-config-next/typescript";

// AC27: the page stores nothing, calls nothing and evaluates nothing.
const banned = "AC27: the landing page has no storage, network or eval.";
const storage = ["localStorage", "sessionStorage", "indexedDB", "fetch", "XMLHttpRequest", "WebSocket", "EventSource", "eval", "Function"];

const eslintConfig = defineConfig([
  ...nextVitals,
  ...nextTs,
  {
    files: ["src/**/*.{ts,tsx}"],
    rules: {
      // Static export with images.unoptimized: next/image would emit the same <img> with inline styles (AC20).
      "@next/next/no-img-element": "off",
      "react/no-danger": "error",
      "no-eval": "error",
      "no-implied-eval": "error",
      "no-new-func": "error",
      "no-restricted-globals": ["error", ...storage.map((name) => ({ name, message: banned }))],
      "no-restricted-properties": [
        "error",
        ...["window", "globalThis", "self"].flatMap((object) => storage.map((property) => ({ object, property, message: banned }))),
        { object: "document", property: "cookie", message: banned },
        { object: "navigator", property: "sendBeacon", message: banned },
        { object: "navigator", property: "serviceWorker", message: banned },
      ],
      "no-restricted-syntax": [
        "error",
        { selector: "JSXAttribute[name.name='dangerouslySetInnerHTML']", message: banned },
        { selector: "JSXAttribute[name.name='style']", message: "AC20: no inline style attributes; use classes or CSS variables set via CSSOM." },
      ],
    },
  },
  globalIgnores([".next/**", "out/**", "build/**", "next-env.d.ts", "coverage/**", "playwright-report/**", "test-results/**", ".wrangler/**", ".wrangler-dry/**", ".lighthouseci/**"]),
]);

export default eslintConfig;
