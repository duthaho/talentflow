import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const TAGS = ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22a", "wcag22aa"];

for (const width of [390, 1440]) {
  for (const colorScheme of ["light", "dark"] as const) {
    test.describe(`${width}px ${colorScheme}`, () => {
      test.use({ viewport: { width, height: 900 }, colorScheme });

      test("AC17: home with the demo in use has no WCAG A/AA violations", async ({ page }) => {
        await page.goto("/");
        const height = await page.evaluate(() => document.documentElement.scrollHeight);
        for (let y = 0; y <= height; y += 600) await page.mouse.wheel(0, 600);
        await page.getByRole("button", { name: /^Move Sam Kowalski/ }).click();
        await page.getByRole("menuitem", { name: "Screening", exact: true }).click();
        await page.getByRole("button", { name: /^Move Sam Kowalski/ }).click();
        await expect(page.getByRole("menu")).toBeVisible();
        const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
        expect(results.violations.map((v) => `${v.id}: ${v.nodes.map((n) => n.target.join(" ")).join(", ")}`)).toEqual([]);
      });

      test("AC17: the 404 page has no WCAG A/AA violations", async ({ page }) => {
        await page.goto("/missing/");
        const results = await new AxeBuilder({ page }).withTags(TAGS).analyze();
        expect(results.violations.map((v) => v.id)).toEqual([]);
      });
    });
  }
}
