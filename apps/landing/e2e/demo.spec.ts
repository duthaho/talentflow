import { expect, type Page, test } from "@playwright/test";

const row = (page: Page, name: string) => page.locator(".row", { hasText: name });

async function moveByPointer(page: Page, name: string, to: string) {
  await row(page, name).getByRole("button", { name: new RegExp(`^Move ${name}`) }).click();
  await page.getByRole("menu", { name: `Move ${name} to` }).getByRole("menuitem", { name: to, exact: true }).click();
}

test.beforeEach(async ({ page }) => {
  await page.goto("/#demo");
  await expect(page.getByRole("tablist", { name: "Filter candidates by stage" })).toBeVisible();
});

test("AC10: an allowed move bumps the version, writes audit and shows the envelope @smoke", async ({ page }) => {
  await moveByPointer(page, "Sam Kowalski", "Screening");
  await expect(row(page, "Sam Kowalski")).toContainText("Screening");
  await expect(row(page, "Sam Kowalski")).toContainText("v2");
  await expect(page.getByTestId("verdict")).toContainText("Sam Kowalski is now in Screening.");
  await expect(page.getByTestId("version")).toHaveText("v1 → v2");
  const audit = JSON.parse((await page.getByTestId("audit").textContent()) ?? "{}");
  expect(audit).toMatchObject({ action: "candidate_case.stage_transitioned", metadata: { from_stage: "applied", to_stage: "screening", version: 2 } });
  const envelope = JSON.parse((await page.getByTestId("envelope").textContent()) ?? "{}");
  expect(envelope).toMatchObject({ specversion: "1.0", type: "candidate_case.stage_changed.v1", data: { from_stage: "applied", to_stage: "screening", version: 2 } });
  for (const field of ["id", "source", "time", "datacontenttype", "subject", "tenantid", "correlationid", "causationid"]) expect(envelope).toHaveProperty(field);
  await expect(page.getByRole("status").filter({ hasText: "moved to Screening" })).toHaveCount(1);
});

test("AC17: step text is at full contrast while the ticks animate", async ({ page }) => {
  await moveByPointer(page, "Sam Kowalski", "Screening");
  const faded = await page.locator(".outcome__steps li, .outcome__steps li > span:not(.tick)").evaluateAll((els) =>
    els.filter((el) => getComputedStyle(el).opacity !== "1" || el.getAnimations().length > 0).map((el) => el.className || el.textContent),
  );
  expect(faded).toEqual([]);
});

const REFUSALS: [string, string, string][] = [
  ["Sam Kowalski", "Hired", "Invalid candidate stage transition: applied -> hired"],
  ["Noor Haddad", "Withdrawn", "Invalid candidate stage transition: hired -> withdrawn"],
  ["Noor Haddad", "Offer approved", "Offer stages can only be changed through the offers flow"],
  ["Amara Okafor", "Offer pending", "Offer stages can only be changed through the offers flow"],
  ["Diego Alvarez", "Offer approved", "Offer stages can only be changed through the offers flow"],
];
for (const [name, to, detail] of REFUSALS) {
  test(`AC11: ${name} → ${to} is refused with the API's reason`, async ({ page }) => {
    const before = await row(page, name).locator(".row__meta").textContent();
    await moveByPointer(page, name, to);
    await expect(page.getByTestId("verdict")).toContainText(detail);
    await expect(row(page, name).locator(".row__meta")).toHaveText(before ?? "");
    await expect(page.locator('[role="status"][aria-live="polite"]')).toHaveText(`Refused: ${detail}`);
  });
}

test("AC11a: the seeded approved-offer candidate can be hired", async ({ page }) => {
  await moveByPointer(page, "Priya Raman", "Hired");
  await expect(row(page, "Priya Raman")).toContainText("Hired");
  await expect(page.getByTestId("verdict")).toContainText("offer was approved through the offers flow");
});

test("AC12: keyboard only: open the menu, move, refuse, reset @smoke", async ({ page }) => {
  const move = page.getByRole("button", { name: "Move Mai Linh Tran, now Applied" });
  await move.focus();
  await page.keyboard.press("Enter");
  const menu = page.getByRole("menu", { name: "Move Mai Linh Tran to" });
  await expect(menu.getByRole("menuitem").first()).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(row(page, "Mai Linh Tran")).toContainText("Screening");
  await expect(page.getByRole("button", { name: "Move Mai Linh Tran, now Screening" })).toBeFocused();

  await page.keyboard.press("Enter");
  await page.keyboard.press("End");
  await page.keyboard.press("ArrowUp");
  await page.keyboard.press("ArrowUp");
  await expect(menu.getByRole("menuitem", { name: "Hired" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByTestId("verdict")).toContainText("screening -> hired");

  await page.keyboard.press("Enter");
  await page.keyboard.press("Escape");
  await expect(menu).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Move Mai Linh Tran, now Screening" })).toBeFocused();

  const tabs = page.getByRole("tab");
  await tabs.first().focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: /^Applied/ })).toBeFocused();
  await expect(page.getByRole("tab", { name: /^Applied/ })).toHaveAttribute("aria-selected", "true");

  const reset = page.getByRole("button", { name: "Reset demo" });
  await reset.focus();
  await page.keyboard.press("Enter");
  await expect(row(page, "Mai Linh Tran")).toContainText("Applied");
  const outline = await reset.evaluate((el) => getComputedStyle(el).outlineStyle);
  expect(outline).not.toBe("none");
});

test("AC13: reset restores the initial data", async ({ page }) => {
  const initial = await page.locator(".register__list").textContent();
  await moveByPointer(page, "Sam Kowalski", "Screening");
  await moveByPointer(page, "Jonas Weber", "Interviewing");
  await page.getByRole("button", { name: "Reset demo" }).click();
  await expect(page.locator(".register__list")).toHaveText(initial ?? "");
  await expect(page.locator(".outcome__history")).toHaveCount(0);
});
