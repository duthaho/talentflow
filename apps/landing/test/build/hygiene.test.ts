import { createHash } from "node:crypto";
import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import { describe, expect, it } from "vitest";

const OUT = path.resolve(__dirname, "../../out");

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const full = path.join(dir, name);
    return statSync(full).isDirectory() ? files(full) : [full];
  });
}

const all = files(OUT);
const rel = (f: string) => path.relative(OUT, f);
const html = all.filter((f) => f.endsWith(".html")).map((f) => ({ file: rel(f), text: readFileSync(f, "utf8") }));
const textual = all.filter((f) => /\.(html|js|css|txt|xml|webmanifest|json|svg)$/.test(f) || path.basename(f) === "_headers");
const attrs = (text: string, name: string) => [...text.matchAll(new RegExp(`\\s${name}="([^"]*)"`, "gi"))].map((m) => m[1]);

describe("build output hygiene", () => {
  it("exports the home page and the 404 page", () => {
    expect(html.map((h) => h.file)).toEqual(expect.arrayContaining(["index.html", "404.html"]));
  });

  it("C1: no mailto: or address-like string in any HTML page", () => {
    for (const { file, text } of html) {
      expect(text, file).not.toMatch(/mailto:/i);
      expect(text.match(/[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}/g) ?? [], file).toEqual([]);
    }
  });

  it("C3: no absolute http:// URL in href or src", () => {
    for (const { file, text } of html) {
      for (const value of [...attrs(text, "href"), ...attrs(text, "src"), ...attrs(text, "srcSet"), ...attrs(text, "content")]) {
        expect(value, file).not.toMatch(/http:\/\//i);
      }
    }
  });

  it("AC20/AC20a: CSP meta is first after charset, and every inline script is hashed", () => {
    for (const { file, text } of html) {
      expect(text, file).toMatch(/^<!DOCTYPE html><html lang="en"[^>]*><head><meta charSet="utf-8"\/><meta http-equiv="Content-Security-Policy" content="/);
      const csp = text.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)![1];
      const script = csp.split("; ").find((d) => d.startsWith("script-src "))!;
      expect(script, file).not.toMatch(/unsafe-inline|unsafe-eval/);
      for (const m of text.matchAll(/<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi)) {
        const hash = `'sha256-${createHash("sha256").update(m[1], "utf8").digest("base64")}'`;
        expect(script, `${file}: unhashed inline script`).toContain(hash);
      }
    }
  });

  it("AC20/AC20a: no inline styles, event handler attributes or javascript: URLs", () => {
    for (const { file, text } of html) {
      expect(text, file).not.toMatch(/<style\b/i);
      expect(text, file).not.toMatch(/\sstyle="/i);
      expect(text, file).not.toMatch(/<[^>]+\son[a-z]+=/i);
      expect(text, file).not.toMatch(/javascript:/i);
    }
  });

  it("AC24: no source maps or env files", () => {
    expect(all.filter((f) => f.endsWith(".map") || path.basename(f).startsWith(".env")).map(rel)).toEqual([]);
  });

  it("AC24: only allow-listed NEXT_PUBLIC_ values and no secrets", () => {
    const allowed: string[] = [];
    const secrets = [
      /-----BEGIN [A-Z ]*PRIVATE KEY-----/,
      /\bAKIA[0-9A-Z]{16}\b/,
      /\bgh[pousr]_[A-Za-z0-9]{36,}\b/,
      /\bgithub_pat_[A-Za-z0-9_]{40,}\b/,
      /\bxox[baprs]-[A-Za-z0-9-]{10,}/,
      /\bsk_(live|test)_[A-Za-z0-9]{16,}/,
      /CLOUDFLARE_(API_TOKEN|ACCOUNT_ID)/,
    ];
    // The account ID is compared only when the environment provides it; its value never lives in the repo.
    const accountId = process.env.CLOUDFLARE_ACCOUNT_ID;
    for (const f of textual) {
      const text = readFileSync(f, "utf8");
      for (const name of text.match(/NEXT_PUBLIC_[A-Z0-9_]+/g) ?? []) expect(allowed, rel(f)).toContain(name);
      for (const pattern of secrets) expect(text, `${rel(f)} matches ${pattern}`).not.toMatch(pattern);
      if (accountId) expect(text.includes(accountId), `${rel(f)} contains the Cloudflare account ID`).toBe(false);
    }
  });

  it("AC24: localhost only in the allow-listed quick-start text", () => {
    const allowed = "Web app on localhost:3000. Sign in with a seeded sample account.";
    // Next's URL polyfill (WHATWG host parsing) compares against the literal "localhost".
    const polyfill = /"localhost"===\w+\.host/g;
    for (const f of textual) {
      const text = readFileSync(f, "utf8").split(allowed).join("").replace(polyfill, "");
      expect(text, rel(f)).not.toMatch(/localhost|127\.0\.0\.1|:8000\b/);
    }
  });

  it("AC26: author info is the name and GitHub profile only", () => {
    for (const { file, text } of html) {
      const external = [...attrs(text, "href"), ...attrs(text, "src")].filter((v) => /^https?:/.test(v));
      for (const url of external) {
        expect(url, file).toMatch(/^https:\/\/(github\.com\/duthaho(\/talentflow([#/].*)?)?|talentflow\.duthaho\.dev\/.*)$/);
      }
      expect(text, file).not.toMatch(/\+?\d{2,3}[ .-]?\d{3}[ .-]?\d{3}[ .-]?\d{3,4}\b(?![^<]*sha256)/);
      expect(text, file).not.toMatch(/avatars\.githubusercontent|gravatar/i);
    }
  });

  it("_headers is generated", () => {
    expect(readFileSync(path.join(OUT, "_headers"), "utf8")).toContain("no-transform");
  });
});
