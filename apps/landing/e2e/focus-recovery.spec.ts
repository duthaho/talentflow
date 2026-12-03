import { expect, test } from "@playwright/test";

test("AC12/AC17: Show all stages preserves keyboard focus after recovering from an empty filter", async ({ page }) => {
  await page.goto("/#demo");
  const approved = page.getByRole("tab", { name: /^Offer approved/ });
  await approved.focus();
  await page.keyboard.press("Enter");
  await page.getByRole("button", { name: /^Move Priya Raman/ }).focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("End");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(page.getByRole("menuitem", { name: "Hired", exact: true })).toBeFocused();
  await page.keyboard.press("Enter");

  const showAll = page.getByRole("button", { name: "Show all stages" });
  await expect(showAll).toBeFocused();
  await expect(showAll).toHaveAccessibleDescription("No sample candidates are in Offer approved right now.");
  await page.keyboard.press("Enter");

  await expect(page.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  await expect(page.locator(".register__list .row")).toHaveCount(7);
  await expect(showAll).toHaveCount(0);
  // The recovery button has unmounted; focus must transfer to a surviving control.
  await expect(page.locator(".folder button:focus")).toHaveCount(1);
});
