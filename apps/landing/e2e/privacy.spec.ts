import { expect, type Page, test } from "@playwright/test";

async function scrollAll(page: Page) {
  const height = await page.evaluate(() => document.documentElement.scrollHeight);
  for (let y = 0; y <= height; y += 500) {
    await page.mouse.wheel(0, 500);
    await page.waitForTimeout(60);
  }
}

async function useDemo(page: Page) {
  await page.locator("#demo").scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: /^Move Sam Kowalski/ }).click();
  await page.getByRole("menuitem", { name: "Screening", exact: true }).click();
  await page.getByRole("button", { name: /^Move Sam Kowalski/ }).click();
  await page.getByRole("menuitem", { name: "Hired", exact: true }).click();
  await page.getByRole("button", { name: "Reset demo" }).click();
}

async function storage(page: Page) {
  return page.evaluate(async () => ({
    local: localStorage.length,
    session: sessionStorage.length,
    cookie: document.cookie,
    idb: (await indexedDB.databases()).length,
    caches: (await caches.keys()).length,
    sw: (await navigator.serviceWorker.getRegistrations()).length,
  }));
}

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    (window as unknown as { __violations: string[] }).__violations = [];
    document.addEventListener("securitypolicyviolation", (e) => (window as unknown as { __violations: string[] }).__violations.push(`${e.violatedDirective} ${e.blockedURI}`));
  });
});

for (const path of ["/", "/missing/"]) {
  test(`AC13/AC19/AC20a: ${path} makes no request after load, stores nothing, violates no CSP`, async ({ page, context, baseURL }) => {
    const all: string[] = [];
    page.on("request", (r) => all.push(r.url()));
    page.on("pageerror", (e) => all.push(`pageerror ${e.message}`));
    await page.goto(path, { waitUntil: "load" });
    await page.waitForLoadState("networkidle");
    await scrollAll(page);
    await page.waitForLoadState("networkidle");
    const afterLoad: string[] = [];
    page.on("request", (r) => afterLoad.push(r.url()));
    if (path === "/") await useDemo(page);
    await scrollAll(page);
    await page.waitForTimeout(500);

    expect(afterLoad, "requests triggered by using the page").toEqual([]);
    expect(all.filter((u) => !u.startsWith(baseURL!)), "third-party requests or page errors").toEqual([]);
    expect(await context.cookies()).toEqual([]);
    expect(await storage(page)).toEqual({ local: 0, session: 0, cookie: "", idb: 0, caches: 0, sw: 0 });
    expect(await page.evaluate(() => (window as unknown as { __violations: string[] }).__violations)).toEqual([]);
  });
}
