import { readdirSync } from "node:fs";

import { expect, test } from "@playwright/test";

const COMMON: Record<string, string> = {
  "content-security-policy": "frame-ancestors 'none'; object-src 'none'; base-uri 'self'; form-action 'none'",
  "strict-transport-security": "max-age=31536000; includeSubDomains",
  "x-content-type-options": "nosniff",
  "referrer-policy": "strict-origin-when-cross-origin",
  "cross-origin-opener-policy": "same-origin",
  "permissions-policy":
    "accelerometer=(), autoplay=(), camera=(), display-capture=(), encrypted-media=(), fullscreen=(), geolocation=(), gyroscope=(), magnetometer=(), microphone=(), midi=(), payment=(), picture-in-picture=(), publickey-credentials-get=(), screen-wake-lock=(), usb=(), xr-spatial-tracking=()",
};
const HTML_CACHE = "public, max-age=0, must-revalidate, no-transform";
const chunk = readdirSync("out/_next/static/chunks").find((f) => f.endsWith(".js"));

// AC20b: effective headers per path, after Cloudflare's _headers merge.
const CASES: [string, number, string][] = [
  ["/", 200, HTML_CACHE],
  ["/index.html", 307, HTML_CACHE],
  [`/_next/static/chunks/${chunk}`, 200, "public, max-age=31536000, immutable"],
  ["/favicon.svg", 200, HTML_CACHE],
  ["/no-such-page/", 404, HTML_CACHE],
  ["/_headers", 404, HTML_CACHE],
];

for (const [path, status, cache] of CASES) {
  test(`effective headers for ${path}`, async ({ request }) => {
    const response = await request.get(path, { maxRedirects: 0 });
    expect(response.status()).toBe(status);
    const headers = response.headersArray();
    for (const [name, value] of Object.entries(COMMON)) {
      expect(headers.filter((h) => h.name.toLowerCase() === name).map((h) => h.value), name).toEqual([value]);
    }
    expect(headers.filter((h) => h.name.toLowerCase() === "cache-control").map((h) => h.value)).toEqual([cache]);
    expect(headers.find((h) => h.name.toLowerCase() === "speculation-rules")).toBeUndefined();
  });
}

test("the 404 page is the styled custom page with a link home (AC6)", async ({ page }) => {
  const response = await page.goto("/missing/deeper/path");
  expect(response?.status()).toBe(404);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("This page is not in the file.");
  await expect(page.getByRole("link", { name: "Back to the case file" })).toHaveAttribute("href", "/");
});
