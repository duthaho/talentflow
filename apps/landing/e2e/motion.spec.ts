import { expect, test } from "@playwright/test";

test.describe("reduced motion (AC18) @smoke", () => {
  test.use({ colorScheme: "light", reducedMotion: "reduce" });

  test("nothing animates and every state change is still shown", async ({ page }) => {
    await page.goto("/");
    await expect(page.locator(".stamp-seal")).toHaveClass(/is-on/);
    await expect(page.getByRole("button", { name: /Pause/ })).toBeHidden();
    const height = await page.evaluate(() => document.documentElement.scrollHeight);
    for (let y = 0; y <= height; y += 600) await page.mouse.wheel(0, 600);
    await page.getByRole("button", { name: /^Move Sam Kowalski/ }).click();
    await page.getByRole("menuitem", { name: "Screening", exact: true }).click();
    await expect(page.getByTestId("version")).toHaveText("v1 → v2");
    const running = await page.evaluate(() =>
      document.getAnimations().filter((a) => a.playState === "running" && Number(a.effect?.getComputedTiming().duration ?? 0) > 1).length,
    );
    expect(running).toBe(0);
  });
});

test("the hero animation pauses completely (WCAG 2.2.2)", async ({ page }) => {
  await page.goto("/");
  await page.waitForTimeout(1500);
  await page.getByRole("button", { name: /Pause/ }).click();
  const snapshot = () => page.locator(".desk").evaluate((el) => el.innerHTML);
  const before = await snapshot();
  await page.waitForTimeout(3000);
  expect(await snapshot()).toBe(before);
  await page.getByRole("button", { name: /Play/ }).click();
  await expect.poll(snapshot, { timeout: 8000 }).not.toBe(before);
});
