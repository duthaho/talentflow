import { execFileSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import path from "node:path";

import type { Locator, Page } from "@playwright/test";

import { expect, hireCandidate, test } from "./fixtures";

const REPO = path.resolve(process.cwd(), "..");
const HAPPY_PATH_DEADLINE_MS = 30_000;
// provision_account keeps its real policy: five attempts 10/30/120/300 s apart, then compensation.
const COMPENSATION_DEADLINE_MS = 12 * 60_000;

type Approved = { id: string; name: string; requisitionId: string };
type Saga = { id: string; status: string; version: number; start_date: string; tasks: { due_date: string }[] };

function utcDate(offsetDays: number): string {
  const today = new Date();
  return new Date(Date.UTC(today.getUTCFullYear(), today.getUTCMonth(), today.getUTCDate() + offsetDays)).toISOString().slice(0, 10);
}

// The documented compensation demo (docs/onboarding.md): set the step, then recreate only the worker.
// --no-deps matters: recreating flagd as a dependency turns the gate off until flagd is back.
function recreateOnboardingWorker(fault: string) {
  execFileSync("docker", ["compose", "up", "--detach", "--no-deps", "--force-recreate", "--wait", "onboarding-worker"], {
    cwd: REPO,
    stdio: "inherit",
    env: { ...process.env, ONBOARDING_FAULT_INJECTION: fault },
  });
}

async function call(page: Page, method: "POST" | "PATCH", url: string, data: unknown, version?: number) {
  const headers: Record<string, string> = { origin: new URL(page.url()).origin };
  if (version !== undefined) headers["if-match"] = `"${version}"`;
  const response = await page.request.fetch(`/api/tf${url}`, { method, headers, data });
  expect(response.ok(), `${method} ${url} → ${response.status()}`).toBeTruthy();
  return response.json();
}

// The browser flow up to an approved offer is covered by hiring.spec.ts; here the real API sets it up.
async function offerApproved(recruiter: Page, manager: Page, admin: Page): Promise<Approved> {
  const suffix = randomUUID().slice(0, 8);
  const requisition = await call(recruiter, "POST", "/v1/requisitions", { title: `Onboarding engineer ${suffix}`, department: "E2E Engineering" });
  let candidate = await call(recruiter, "POST", "/v1/candidate-cases", {
    requisition_id: requisition.id,
    first_name: "E2E",
    last_name: `Hire${suffix}`,
    email: `e2e-hire-${suffix}@example.test`,
  });
  for (const stage of ["screening", "interviewing"]) {
    candidate = await call(recruiter, "PATCH", `/v1/candidate-cases/${candidate.id}/stage`, { target_stage: stage }, candidate.version);
  }
  let offer = await call(recruiter, "POST", `/v1/candidate-cases/${candidate.id}/offers`, { title: "Engineer", annual_salary: 90000, currency: "EUR" });
  offer = await call(manager, "POST", `/v1/offers/${offer.id}/approvals`, { decision: "approved", reason: "E2E" }, offer.version);
  await call(admin, "POST", `/v1/offers/${offer.id}/approvals`, { decision: "approved", reason: "E2E" }, offer.version);
  return { id: candidate.id, name: `E2E Hire${suffix}`, requisitionId: requisition.id };
}

async function saga(page: Page, candidateId: string): Promise<Saga> {
  const response = await page.request.get(`/api/tf/v1/candidate-cases/${candidateId}/onboarding`);
  expect(response.status()).toBe(200);
  return response.json();
}

function panel(page: Page): Locator {
  return page.getByRole("region", { name: "Onboarding", exact: true });
}

function step(page: Page, label: string): Locator {
  return panel(page).getByRole("list", { name: "Onboarding steps" }).getByRole("listitem").filter({ hasText: label });
}

async function expectOnboardingGateOn(page: Page) {
  await expect
    .poll(async () => {
      const response = await page.request.get("/api/tf/v1/me");
      return response.ok() ? ((await response.json()) as { features: { onboarding: boolean } }).features.onboarding : false;
    }, { timeout: 30_000, intervals: [500] })
    .toBe(true);
}

async function openCandidate(page: Page, candidateId: string) {
  await page.goto(`/candidates/${candidateId}`);
  await expect(panel(page)).toHaveAttribute("aria-busy", "false");
  await expect(panel(page).getByRole("list", { name: "Onboarding steps" })).toBeVisible();
}

async function expectNoControls(page: Page) {
  await expect(panel(page).getByRole("button", { name: /Retry onboarding|Cancel onboarding/ })).toHaveCount(0);
}

test.describe.configure({ mode: "serial" });

test("a recruiter hires with a start date and the panel shows every onboarding step succeed within 30 s", async ({ actor }) => {
  const recruiter = await actor("recruiter");
  await recruiter.goto("/candidates");
  await expectOnboardingGateOn(recruiter);
  const candidate = await offerApproved(recruiter, await actor("manager"), await actor("admin"));
  await recruiter.goto(`/candidates?requisition=${candidate.requisitionId}`);

  await recruiter.getByLabel(`Move ${candidate.name} to stage`, { exact: true }).selectOption("hired");
  const dialog = recruiter.getByRole("dialog", { name: "Hire candidate" });
  await dialog.getByLabel("Start date (optional)").fill(utcDate(366));
  const rejected = recruiter.waitForResponse((res) => res.url().endsWith("/stage") && res.request().method() === "PATCH");
  await dialog.getByRole("button", { name: "Hire", exact: true }).click();
  expect((await rejected).status()).toBe(422);
  await expect(dialog.getByText(/within today through today \+365 UTC/)).toBeVisible();
  await expect(dialog.getByLabel("Start date (optional)")).toHaveAttribute("aria-invalid", "true");
  await dialog.getByRole("button", { name: "Cancel", exact: true }).click();

  const startDate = utcDate(30);
  const hired = await hireCandidate(recruiter, candidate.name, startDate);
  const hiredAt = Date.now();
  expect(hired.request().postDataJSON()).toEqual({ target_stage: "hired", start_date: startDate });

  await openCandidate(recruiter, candidate.id);
  await expect(panel(recruiter).getByLabel("Onboarding status: Completed")).toBeVisible({ timeout: HAPPY_PATH_DEADLINE_MS - (Date.now() - hiredAt) });
  expect(Date.now() - hiredAt).toBeLessThan(HAPPY_PATH_DEADLINE_MS);
  for (const label of ["Create employee record", "Provision account", "Schedule day-1 tasks", "Notify the team"]) {
    await expect(panel(recruiter).getByLabel(`${label}: Succeeded`, { exact: true })).toBeVisible();
  }
  const record = await saga(recruiter, candidate.id);
  expect(record.status).toBe("completed");
  expect(record.start_date).toBe(startDate);
  expect(record.tasks).toHaveLength(4);
  expect(record.tasks.every((task) => task.due_date === startDate)).toBe(true);
  await expect(panel(recruiter).getByRole("list", { name: "Onboarding tasks" }).getByRole("listitem")).toHaveCount(4);
  await expectNoControls(recruiter);
});

test("an injected provisioning fault compensates; an admin cancels one saga and retries another", async ({ actor }) => {
  test.setTimeout(COMPENSATION_DEADLINE_MS + 5 * 60_000);
  const recruiter = await actor("recruiter");
  const admin = await actor("admin");
  await recruiter.goto("/candidates");
  await admin.goto("/candidates");
  let faulty = false;
  try {
    recreateOnboardingWorker("provision_account");
    faulty = true;
    await expectOnboardingGateOn(recruiter);
    await expectOnboardingGateOn(admin);
    const compensating = await offerApproved(recruiter, await actor("manager"), admin);
    const cancelling = await offerApproved(recruiter, await actor("manager"), admin);
    for (const candidate of [compensating, cancelling]) {
      await recruiter.goto(`/candidates?requisition=${candidate.requisitionId}`);
      await hireCandidate(recruiter, candidate.name);
    }

    await openCandidate(admin, cancelling.id);
    await expect(step(admin, "Provision account")).toContainText("Waiting to retry", { timeout: 60_000 });
    await expect(step(admin, "Provision account")).toContainText("Last error");
    await panel(admin).getByRole("button", { name: "Cancel onboarding", exact: true }).click();
    const confirm = admin.getByRole("alertdialog", { name: "Cancel onboarding?" });
    const cancel = admin.waitForResponse((res) => res.url().endsWith("/cancel") && res.request().method() === "POST");
    await confirm.getByRole("button", { name: "Cancel onboarding", exact: true }).click();
    const cancelled = await cancel;
    expect(cancelled.status()).toBe(202);
    expect(await cancelled.request().headerValue("if-match")).toMatch(/^"\d+"$/);
    expect(await cancelled.request().headerValue("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
    await expect(panel(admin).getByRole("status")).toContainText("Onboarding cancelled.");
    await expect(panel(admin).getByLabel("Onboarding status: Cancelled")).toBeVisible({ timeout: 120_000 });
    await expect(panel(admin).getByLabel(/^Create employee record: Succeeded, Undone$/)).toBeVisible();
    await expectNoControls(admin);

    await openCandidate(recruiter, compensating.id);
    await expect(step(recruiter, "Provision account")).toContainText("Waiting to retry", { timeout: 60_000 });
    await expectNoControls(recruiter);
    await expect(panel(recruiter).getByLabel("Onboarding status: Undone")).toBeVisible({ timeout: COMPENSATION_DEADLINE_MS });
    await expect(step(recruiter, "Provision account")).toContainText("Attempts5");
    await expect(panel(recruiter).getByLabel(/^Create employee record: Succeeded, Undone$/)).toBeVisible();
    await expectNoControls(recruiter);

    recreateOnboardingWorker("");
    faulty = false;
    await expectOnboardingGateOn(admin);
    await openCandidate(admin, compensating.id);
    const before = await saga(admin, compensating.id);
    const retry = admin.waitForResponse((res) => res.url().endsWith("/retry") && res.request().method() === "POST");
    await panel(admin).getByRole("button", { name: "Retry onboarding", exact: true }).click();
    const retried = await retry;
    expect(retried.status()).toBe(202);
    expect(await retried.request().headerValue("if-match")).toBe(`"${before.version}"`);
    expect(await retried.request().headerValue("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
    await expect(panel(admin).getByRole("status")).toContainText("Onboarding restarted from the first step.");
    await expect(panel(admin).getByText("Attempt 2")).toBeVisible();
    await expect(panel(admin).getByLabel("Onboarding status: Completed")).toBeVisible({ timeout: 60_000 });
    await expectNoControls(admin);
  } finally {
    if (faulty) recreateOnboardingWorker("");
  }
});
