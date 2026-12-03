import { createHash } from "node:crypto";

// Inline <script> elements (no src). Their text is hashed exactly as the browser sees it.
const INLINE_SCRIPT = /<script\b(?![^>]*\bsrc=)[^>]*>([\s\S]*?)<\/script>/gi;
const CHARSET = /<meta charSet="utf-8"\/>|<meta charset="utf-8"\s*\/?>/i;

export const PAGE_DIRECTIVES = [
  ["default-src", "'self'"],
  ["style-src", "'self'"],
  ["img-src", "'self' data:"],
  ["font-src", "'self'"],
  ["connect-src", "'self'"],
  ["object-src", "'none'"],
  ["base-uri", "'self'"],
  ["form-action", "'none'"],
  ["frame-src", "'none'"],
  ["worker-src", "'none'"],
  ["manifest-src", "'self'"],
];

// Directives a meta CSP cannot carry, or that do not touch scripts, go out as a response header (AC20b).
export const HEADER_CSP = "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'none'";

export const PERMISSIONS_POLICY = [
  "accelerometer", "autoplay", "camera", "display-capture", "encrypted-media", "fullscreen", "geolocation", "gyroscope",
  "magnetometer", "microphone", "midi", "payment", "picture-in-picture", "publickey-credentials-get", "screen-wake-lock",
  "usb", "xr-spatial-tracking",
].map((feature) => `${feature}=()`).join(", ");

export const HTML_CACHE = "public, max-age=0, must-revalidate, no-transform";
export const STATIC_CACHE = "public, max-age=31536000, immutable";

export function sha256(text) {
  return `sha256-${createHash("sha256").update(text, "utf8").digest("base64")}`;
}

export function inlineScripts(html) {
  return [...html.matchAll(INLINE_SCRIPT)].map((m) => m[1]);
}

export function pageCsp(hashes) {
  const script = ["'self'", ...[...new Set(hashes)].map((h) => `'${h}'`)].join(" ");
  const directives = [...PAGE_DIRECTIVES];
  directives.splice(1, 0, ["script-src", script]);
  return directives.map(([name, value]) => `${name} ${value}`).join("; ");
}

export function injectCsp(html) {
  if (/http-equiv="Content-Security-Policy"/i.test(html)) throw new Error("page already carries a CSP meta");
  const match = html.match(CHARSET);
  if (!match) throw new Error("no <meta charset> to anchor the CSP meta after");
  const csp = pageCsp(inlineScripts(html).map(sha256));
  const meta = `<meta http-equiv="Content-Security-Policy" content="${csp}"/>`;
  return html.replace(CHARSET, `${match[0]}${meta}`);
}

export function headersFile() {
  return [
    "/*",
    `  Content-Security-Policy: ${HEADER_CSP}`,
    "  Strict-Transport-Security: max-age=31536000; includeSubDomains",
    "  X-Content-Type-Options: nosniff",
    "  Referrer-Policy: strict-origin-when-cross-origin",
    `  Permissions-Policy: ${PERMISSIONS_POLICY}`,
    "  Cross-Origin-Opener-Policy: same-origin",
    `  Cache-Control: ${HTML_CACHE}`,
    "",
    "/_next/static/*",
    "  ! Cache-Control",
    `  Cache-Control: ${STATIC_CACHE}`,
    "",
  ].join("\n");
}
