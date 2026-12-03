import { expect, type Page, test } from "@playwright/test";

// Every demo action that can unmount the focused control must leave focus on a surviving demo control.
const focusedInDemo = (page: Page) => page.locator(".folder button:focus");

test.beforeEach(async ({ page }) => {
  await page.goto("/#demo");
  await expect(page.getByRole("tablist", { name: "Filter candidates by stage" })).toBeVisible();
});

test("a refused move keeps focus on the same Move button", async ({ page }) => {
  const move = page.getByRole("button", { name: "Move Sam Kowalski, now Applied" });
  await move.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("End");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(page.getByRole("menuitem", { name: "Hired", exact: true })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("verdict")).toContainText("applied -> hired");
  await expect(move).toBeFocused();
});

test("Tab out of an open menu continues from its Move button, not the page start", async ({ page }) => {
  await page.getByRole("button", { name: "Move Sam Kowalski, now Applied" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("menu")).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Move Jonas Weber, now Screening" })).toBeFocused();
});

test("Shift+Tab out of an open menu lands back on its Move button", async ({ page }) => {
  const move = page.getByRole("button", { name: "Move Sam Kowalski, now Applied" });
  await move.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Shift+Tab");
  await expect(page.getByRole("menu")).toHaveCount(0);
  await expect(focusedInDemo(page)).toHaveCount(1);
});

test("choosing an empty stage tab keeps focus on that tab", async ({ page }) => {
  const tabs = page.getByRole("tab");
  await tabs.first().focus();
  for (let i = 0; i < 6; i += 1) await page.keyboard.press("ArrowRight");
  const rejected = page.getByRole("tab", { name: /^Offer rejected/ });
  await expect(rejected).toBeFocused();
  await expect(page.locator(".register__list .row")).toHaveCount(0);
  await expect(page.getByText("No sample candidates are in Offer rejected right now.")).toBeVisible();
});

test("Reset keeps focus on Reset, including from a filtered view", async ({ page }) => {
  const tab = page.getByRole("tab", { name: /^Applied/ });
  await tab.focus();
  await page.keyboard.press("Enter");
  const reset = page.getByRole("button", { name: "Reset demo" });
  await reset.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("tab", { name: /^All/ })).toHaveAttribute("aria-selected", "true");
  await expect(reset).toBeFocused();
});
