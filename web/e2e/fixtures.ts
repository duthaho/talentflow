import { randomUUID } from "node:crypto";
import { test as base, expect, type BrowserContext, type Page } from "@playwright/test";

import { signIn } from "./sign-in";

type Actor = "recruiter" | "interviewer" | "manager" | "admin" | "other-recruiter";
type StorageState = Awaited<ReturnType<BrowserContext["storageState"]>>;

// Separate OIDC sessions are essential: a role must never inherit another role's cookies.
// These contexts are lazy so the conflict scenario only starts the two actors it uses.
// initialPath applies on first acquisition; null leaves navigation to the caller.
export const test = base.extend<
  { actor: (role: Actor, initialPath?: string | null) => Promise<Page> },
  { actorSessions: Map<Actor, StorageState> }
>({
  actorSessions: [async ({ playwright }, provide, workerInfo) => {
    const startedAt = performance.now();
    const sessions = new Map<Actor, StorageState>();
    for (const role of ["recruiter", "interviewer", "manager", "admin", "other-recruiter"] as const) {
      const request = await playwright.request.newContext({ baseURL: workerInfo.project.use.baseURL });
      try {
        await signIn(request, role === "other-recruiter" ? "recruiter" : role);
        sessions.set(role, await request.storageState());
      } finally {
        await request.dispose();
      }
    }
    console.info(`Actor authentication: ${((performance.now() - startedAt) / 1000).toFixed(2)} s (five sessions per worker)`);
    await provide(sessions);
  }, { scope: "worker", timeout: 60_000 }],
  actor: async ({ browser, baseURL, contextOptions, actorSessions }, provide) => {
    const actors = new Map<Actor, { context: BrowserContext; page: Page }>();
    try {
      await provide(async (role, initialPath = "/interviews") => {
        const existing = actors.get(role);
        if (existing) return existing.page;
        const context = await browser.newContext({ ...contextOptions, baseURL, storageState: actorSessions.get(role), timezoneId: "UTC", viewport: { width: 1440, height: 1000 } });
        const page = await context.newPage();
        actors.set(role, { context, page });
        if (initialPath !== null) {
          await page.goto(initialPath);
          await expect(page).toHaveURL(new URL(initialPath, baseURL).href);
        }
        return page;
      });
    } finally {
      // Playwright's runner records every new context and captures screenshots
      // before it closes, including contexts created outside the page fixture.
      for (const { context } of actors.values()) await context.close();
    }
  },
});

export { expect };

export async function createCandidate(page: Page) {
  const suffix = randomUUID().slice(0, 8);
  const title = `E2E engineer ${suffix}`;
  const name = `E2E Candidate${suffix}`;
  await page.goto("/candidates");
  await page.getByRole("button", { name: "New requisition", exact: true }).click();
  const requisition = page.getByRole("dialog", { name: "New requisition" });
  await requisition.getByLabel("Title", { exact: true }).fill(title);
  await requisition.getByLabel("Department").fill("E2E Engineering");
  await requisition.getByRole("button", { name: "Create requisition", exact: true }).click();
  await expect(requisition).toBeHidden();
  await expect(page.getByLabel("Requisition", { exact: true })).toContainText(title);
  await page.getByRole("button", { name: "New candidate", exact: true }).click();
  const candidate = page.getByRole("dialog", { name: "New candidate" });
  await candidate.getByLabel("First name").fill("E2E");
  await candidate.getByLabel("Last name").fill(`Candidate${suffix}`);
  await candidate.getByLabel("Email", { exact: true }).fill(`e2e-${suffix}@example.test`);
  const created = page.waitForResponse((response) => response.url().endsWith("/api/tf/v1/candidate-cases") && response.request().method() === "POST");
  await candidate.getByRole("button", { name: "Create candidate", exact: true }).click();
  const response = await created;
  expect(response.status()).toBe(201);
  const record = await response.json() as { id: string; version: number; requisition_id: string };
  await expect(candidate).toBeHidden();
  await expect(page.getByRole("region", { name: "Applied", exact: true }).getByText(name, { exact: true })).toBeVisible();
  return { ...record, name, title };
}

export async function moveCandidate(page: Page, name: string, stage: string, label: string) {
  const response = page.waitForResponse((res) => res.url().endsWith("/stage") && res.request().method() === "PATCH");
  await page.getByLabel(`Move ${name} to stage`, { exact: true }).selectOption(stage);
  const moved = await response;
  expect(moved.status()).toBe(200);
  await expect(page.getByRole("region", { name: label, exact: true }).getByText(name, { exact: true })).toBeVisible();
  return moved;
}

export async function hireCandidate(page: Page, name: string, startDate?: string) {
  await page.getByLabel(`Move ${name} to stage`, { exact: true }).selectOption("hired");
  const dialog = page.getByRole("dialog", { name: "Hire candidate" });
  if (startDate) await dialog.getByLabel("Start date (optional)").fill(startDate);
  const response = page.waitForResponse((res) => res.url().endsWith("/stage") && res.request().method() === "PATCH");
  await dialog.getByRole("button", { name: "Hire", exact: true }).click();
  const hired = await response;
  expect(hired.status()).toBe(200);
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("region", { name: "Hired", exact: true }).getByText(name, { exact: true })).toBeVisible();
  return hired;
}
