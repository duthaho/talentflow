import { describe, expect, it } from "vitest";

import { headersFile, injectCsp, inlineScripts, pageCsp, sha256 } from "./csp.mjs";

const page = (body) => `<!DOCTYPE html><html><head><meta charSet="utf-8"/><title>x</title></head><body>${body}</body></html>`;
const cspOf = (html) => html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];

describe("post-build CSP (AC20)", () => {
  it("hashes every inline script and none with a src", () => {
    const html = injectCsp(page('<script>self.a=1</script><script src="/x.js" async=""></script><script id="d">self.b=2</script>'));
    const csp = cspOf(html);
    expect(inlineScripts(html)).toEqual(["self.a=1", "self.b=2"]);
    expect(csp).toContain(`'${sha256("self.a=1")}'`);
    expect(csp).toContain(`'${sha256("self.b=2")}'`);
    expect(csp).not.toMatch(/unsafe-inline|unsafe-eval/);
  });

  it("puts the meta right after the charset", () => {
    expect(injectCsp(page(""))).toMatch(/^<!DOCTYPE html><html><head><meta charSet="utf-8"\/><meta http-equiv="Content-Security-Policy"/);
  });

  it("carries the required directives", () => {
    const csp = pageCsp([]);
    for (const directive of ["default-src 'self'", "script-src 'self'", "connect-src 'self'", "object-src 'none'", "base-uri 'self'", "form-action 'none'", "img-src 'self' data:", "font-src 'self'", "style-src 'self'", "frame-src 'none'", "worker-src 'none'", "manifest-src 'self'"]) {
      expect(csp).toContain(directive);
    }
  });

  it("refuses a page without a charset or with a CSP already", () => {
    expect(() => injectCsp("<html><head></head></html>")).toThrow(/charset/);
    expect(() => injectCsp(injectCsp(page("")))).toThrow(/already/);
  });

  it("a changed script no longer matches its hash (negative control)", () => {
    const csp = cspOf(injectCsp(page("<script>self.a=1</script>")));
    expect(csp).not.toContain(sha256("self.a=2"));
  });
});

describe("_headers (AC20b)", () => {
  const text = headersFile();
  it("removes the inherited Cache-Control for hashed static assets", () => {
    expect(text).toMatch(/\/_next\/static\/\*\n {2}! Cache-Control\n {2}Cache-Control: public, max-age=31536000, immutable/);
  });
  it("sets no-transform and HSTS without preload on everything else", () => {
    expect(text).toContain("Cache-Control: public, max-age=0, must-revalidate, no-transform");
    expect(text).toContain("Strict-Transport-Security: max-age=31536000; includeSubDomains\n");
    expect(text).not.toContain("preload");
  });
});
