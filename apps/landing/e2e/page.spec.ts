import { expect, test } from "@playwright/test";

test.describe("first screen and metadata", () => {
  test("AC4: headline, positioning and both CTAs are visible at 390 px without scrolling", async ({ browser }) => {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
    await page.goto("/");
    for (const locator of [
      page.getByRole("heading", { level: 1 }),
      page.getByText("Multi-tenant hiring workflow, public showcase"),
      page.getByRole("link", { name: "Try the demo" }),
      page.getByRole("link", { name: "View the source" }),
    ]) {
      await expect(locator).toBeInViewport({ ratio: 1 });
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.close();
  });

  test("AC5: lang, title, description, canonical, social cards, icons and manifest", async ({ page, request }) => {
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute("lang", "en");
    await expect(page).toHaveTitle("TalentFlow: every hire, on the record");
    const meta = (sel: string) => page.locator(sel).first().getAttribute("content");
    expect(await meta('meta[name="description"]')).toBeTruthy();
    await expect(page.locator('link[rel="canonical"]')).toHaveAttribute("href", "https://talentflow.duthaho.dev/");
    expect(await meta('meta[property="og:image"]')).toBe("https://talentflow.duthaho.dev/og.png");
    expect(await meta('meta[property="og:image:width"]')).toBe("1200");
    expect(await meta('meta[property="og:image:height"]')).toBe("630");
    expect(await meta('meta[name="twitter:card"]')).toBe("summary_large_image");
    expect(await meta('meta[name="referrer"]')).toBe("strict-origin-when-cross-origin");
    for (const path of ["/robots.txt", "/sitemap.xml", "/manifest.webmanifest", "/favicon.svg", "/favicon.ico", "/apple-touch-icon.png", "/og.png"]) {
      expect((await request.get(path)).status(), path).toBe(200);
    }
    expect(await (await request.get("/robots.txt")).text()).toContain("Sitemap: https://talentflow.duthaho.dev/sitemap.xml");
  });

  test("AC9: pattern links point at the pinned commit", async ({ page }) => {
    await page.goto("/");
    const hrefs = await page.locator("#inside .pattern a").evaluateAll((as) => as.map((a) => a.getAttribute("href")));
    expect(hrefs.length).toBeGreaterThanOrEqual(16);
    for (const href of hrefs) expect(href).toMatch(/^https:\/\/github\.com\/duthaho\/talentflow\/blob\/[0-9a-f]{40}\//);
  });
});
