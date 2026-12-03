import { fileURLToPath } from "node:url";

import { ESLint } from "eslint";
import { describe, expect, it } from "vitest";

const cwd = fileURLToPath(new URL("..", import.meta.url));
const eslint = new ESLint({ cwd });

const lint = async (code) => {
  const [result] = await eslint.lintText(code, { filePath: `${cwd}/src/components/Probe.tsx` });
  return result.messages.filter((m) => m.severity === 2);
};

describe("AC27 ESLint bans", () => {
  it.each([
    "localStorage.setItem('a', '1');",
    "window.sessionStorage.clear();",
    "document.cookie = 'a=1';",
    "indexedDB.open('x');",
    "fetch('/x');",
    "new XMLHttpRequest();",
    "new WebSocket('wss://x');",
    "new EventSource('/x');",
    "navigator.sendBeacon('/x');",
    "navigator.serviceWorker.register('/sw.js');",
    "eval('1');",
    "new Function('return 1');",
    "export const A = () => <div dangerouslySetInnerHTML={{ __html: 'x' }} />;",
    "export const B = () => <div style={{ color: 'red' }} />;",
  ])("rejects %s", async (code) => {
    expect((await lint(`export {};\n${code}\n`)).length).toBeGreaterThan(0);
  }, 30000);

  it("accepts ordinary code", async () => {
    expect(await lint("export const ok = () => <p className=\"x\">{1}</p>;\n")).toEqual([]);
  }, 30000);
});
