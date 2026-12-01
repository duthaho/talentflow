import { expect, test } from "@playwright/test";

for (const scenario of [
  { stage: /^Applied/, candidate: "Sam Kowalski", target: "Screening", count: 1 },
  { stage: /^Offer approved/, candidate: "Priya Raman", target: "Hired", count: 0 },
]) {
  test(`AC12/AC17: focus stays in the demo when ${scenario.candidate} leaves the filtered stage`, async ({ page }) => {
    await page.goto("/#demo");
    const tab = page.getByRole("tab", { name: scenario.stage });
    await tab.focus();
    await page.keyboard.press("Enter");
    await expect(tab).toHaveAttribute("aria-selected", "true");

    const move = page.getByRole("button", { name: new RegExp(`^Move ${scenario.candidate}`) });
    await move.focus();
    await page.keyboard.press("Enter");
    if (scenario.target === "Hired") {
      await page.keyboard.press("End");
      await page.keyboard.press("ArrowUp");
      await page.keyboard.press("ArrowUp");
    }
    const destination = page.getByRole("menuitem", { name: scenario.target, exact: true });
    await expect(destination).toBeFocused();
    await page.keyboard.press("Enter");

    await expect(page.getByTestId("verdict")).toContainText(`${scenario.candidate} is now in ${scenario.target}.`);
    await expect(move).toHaveCount(0);
    await expect(page.locator(".register__list .row")).toHaveCount(scenario.count);
    // The original trigger has unmounted. Keep keyboard users on a surviving
    // demo control rather than dropping focus to the document body.
    await expect(page.locator(".folder button:focus")).toHaveCount(1);
  });
}
