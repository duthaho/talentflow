import { readFileSync, renameSync, writeFileSync } from "node:fs";
import path from "node:path";

import { expect, test } from "./fixtures";
import type { Page } from "@playwright/test";

// DUTH-66 AC8 on the real stack: OpenSearch, the search worker and the API's per-word matching.
const FLAG_FILE = path.join(path.resolve(process.cwd(), ".."), "flags", "talentflow.flagd.json");
const SEED_TENANT = "00000000-0000-4000-8000-000000000001";
const original = readFileSync(FLAG_FILE, "utf8");
const FILLERS = 26;

// Letters only, so each token stays one analyzer token and one name word, and no earlier run matches it.
const token = Array.from({ length: 8 }, () => String.fromCharCode(97 + Math.floor(Math.random() * 26))).join("");
const cap = (word: string) => word[0].toUpperCase() + word.slice(1);
const NGUYEN = `Nguyen${token}`;
const BACKEND = `Backend${token}`;
const DESIGNER = `Designer${token}`;

type Fixture = { ha: string; lan: string; minh: string };

async function post<T>(page: Page, url: string, data: object): Promise<T> {
  const response = await page.request.post(`/api/tf${url}`, { data, headers: { Origin: new URL(page.url()).origin } });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as T;
}

// Fixture N (docs/specs/DUTH-66.md test plan), made unique per run, plus fillers to page through.
async function seedFixtureN(page: Page): Promise<Fixture> {
  const backend = await post<{ id: string }>(page, "/v1/requisitions", { title: `${BACKEND} Engineer`, department: "E2E Search" });
  const designer = await post<{ id: string }>(page, "/v1/requisitions", { title: DESIGNER, department: "E2E Search" });
  const create = (first: string, last: string, requisition: string) =>
    post<{ id: string }>(page, "/v1/candidate-cases", {
      first_name: first,
      last_name: last,
      email: `${first.toLowerCase()}.${token}.${Math.random().toString(36).slice(2, 8)}@example.test`,
      requisition_id: requisition,
    });
  const ha = await create("Ha", NGUYEN, backend.id);
  const minh = await create("Minh", `Tran${token}`, backend.id);
  const lan = await create("Lan", NGUYEN, designer.id);
  for (let index = 0; index < FILLERS; index++) await create("Filler", `${cap(token)}${String.fromCharCode(97 + index)}`, backend.id);
  return { ha: ha.id, lan: lan.id, minh: minh.id };
}

async function apiTotal(page: Page, q: string): Promise<number> {
  const response = await page.request.get(`/api/tf/v1/candidate-search?q=${encodeURIComponent(q)}&limit=1`);
  return response.ok() ? ((await response.json()) as { total: number }).total : -response.status();
}

async function searchFromHeader(page: Page, term: string) {
  const box = page.getByRole("searchbox", { name: "Search candidates" });
  await box.fill(term);
  await box.press("Enter");
  await expect(page.getByRole("heading", { name: `Results for “${term}”` })).toBeVisible();
}

function resultNames(page: Page) {
  return page.getByRole("list", { name: "Candidates" }).getByRole("link");
}

// Every URL the tab ever showed, plus Next.js' history.state, must stay free of the term.
function watchForLeaks(page: Page) {
  const urls: string[] = [];
  page.on("framenavigated", (frame) => {
    if (frame === page.mainFrame()) urls.push(frame.url());
  });
  return async () => {
    const snapshot = await page.evaluate(() => ({ url: location.href, state: JSON.stringify(history.state), title: document.title }));
    const seen = [...urls, snapshot.url, snapshot.state, snapshot.title].join("\n").toLowerCase();
    expect(seen).not.toContain(token);
    expect(seen).not.toMatch(/[?&]q=/);
    return urls;
  };
}

function writeFlags(edit: (flags: Record<string, Record<string, unknown>>) => void) {
  const file = JSON.parse(original) as { flags: Record<string, Record<string, unknown>> };
  edit(file.flags);
  const staging = `${FLAG_FILE}.e2e`;
  writeFileSync(staging, `${JSON.stringify(file, null, 2)}\n`);
  renameSync(staging, FLAG_FILE);
}

function restoreFlags() {
  const staging = `${FLAG_FILE}.e2e`;
  writeFileSync(staging, original);
  renameSync(staging, FLAG_FILE);
}

test.describe.configure({ mode: "serial" });

test.afterEach(() => restoreFlags());

test("a recruiter searches, filters, pages and opens a candidate without the term reaching the URL or history", async ({ actor }) => {
  const recruiter = await actor("recruiter", "/candidates");
  const fixture = await seedFixtureN(recruiter);
  await expect.poll(() => apiTotal(recruiter, BACKEND), { timeout: 30_000, intervals: [500] }).toBe(FILLERS + 2);
  await expect.poll(() => apiTotal(recruiter, NGUYEN), { timeout: 30_000, intervals: [500] }).toBe(2);

  const leaks = watchForLeaks(recruiter);
  const historyBefore = await recruiter.evaluate(() => history.length);

  // Submit: per-word matching from the header box opens the results page.
  await searchFromHeader(recruiter, `${NGUYEN} ${BACKEND.toLowerCase()}`);
  await expect(recruiter).toHaveURL(/\/search$/);
  await expect(resultNames(recruiter)).toHaveText([`Ha ${NGUYEN}`]);
  await leaks();

  // A second search on the results page replaces the term without another history entry.
  await searchFromHeader(recruiter, NGUYEN);
  await expect(resultNames(recruiter)).toHaveCount(2);
  expect((await resultNames(recruiter).allInnerTexts()).sort()).toEqual([`Ha ${NGUYEN}`, `Lan ${NGUYEN}`]);
  expect(await recruiter.evaluate(() => history.length)).toBe(historyBefore + 1);

  // Filters: multi-select facets narrow the results.
  const requisitions = recruiter.getByRole("group", { name: "Requisition" });
  await requisitions.getByRole("checkbox", { name: new RegExp(DESIGNER) }).check();
  await expect(resultNames(recruiter)).toHaveText([`Lan ${NGUYEN}`]);
  await expect(recruiter.getByRole("status").filter({ hasText: "1 candidate" })).toBeVisible();
  await recruiter.getByRole("button", { name: "Clear filters" }).click();
  await expect(resultNames(recruiter)).toHaveCount(2);
  await leaks();

  // Paging: 28 matches over two pages of 25.
  await searchFromHeader(recruiter, BACKEND);
  await expect(recruiter.getByText(`${FILLERS + 2} candidates`, { exact: true })).toBeVisible();
  await expect(resultNames(recruiter)).toHaveCount(25);
  await recruiter.getByRole("button", { name: "Next page" }).click();
  await expect(recruiter.getByText(`${FILLERS + 2} candidates · page 2`)).toBeVisible();
  await expect(resultNames(recruiter)).toHaveCount(3);
  await recruiter.getByRole("button", { name: "Previous page" }).click();
  await expect(resultNames(recruiter)).toHaveCount(25);
  await recruiter.getByRole("button", { name: "Next page" }).click();
  await expect(resultNames(recruiter)).toHaveCount(3);
  await expect(recruiter).toHaveURL(/\/search$/);
  await leaks();

  // Detail navigation, then back and forward.
  await searchFromHeader(recruiter, `${NGUYEN} ${BACKEND}`);
  await recruiter.getByRole("link", { name: `Ha ${NGUYEN}` }).click();
  await expect(recruiter).toHaveURL(new RegExp(`/candidates/${fixture.ha}$`));
  await expect(recruiter.getByRole("heading", { name: `Ha ${NGUYEN}` })).toBeVisible();
  await recruiter.goBack();
  await expect(recruiter).toHaveURL(/\/search$/);
  await expect(recruiter.getByRole("heading", { name: `Results for “${NGUYEN} ${BACKEND}”` })).toBeVisible();
  await expect(resultNames(recruiter)).toHaveText([`Ha ${NGUYEN}`]);
  await recruiter.goForward();
  await expect(recruiter).toHaveURL(new RegExp(`/candidates/${fixture.ha}$`));
  await recruiter.goBack();
  await expect(recruiter).toHaveURL(/\/search$/);
  await recruiter.goBack();
  await expect(recruiter).toHaveURL(/\/candidates$/);

  const urls = await leaks();
  expect(urls.length).toBeGreaterThan(4);
  expect(await recruiter.evaluate(() => history.length)).toBe(historyBefore + 2);
  await recruiter.goForward();
  await expect(recruiter).toHaveURL(/\/search$/);
  await expect(resultNames(recruiter)).toHaveText([`Ha ${NGUYEN}`]);
  await expect(recruiter.getByRole("group", { name: "Stage" })).toBeVisible();
  await recruiter.screenshot({ path: "test-results/search-results.png", fullPage: true });
});

test("interviewers get no search box", async ({ actor }) => {
  const interviewer = await actor("interviewer");
  await expect(interviewer.getByRole("navigation", { name: "Main" })).toBeVisible();
  await expect(interviewer.getByRole("search")).toHaveCount(0);
  expect((await interviewer.request.get("/api/tf/v1/candidate-search?q=nguyen")).status()).toBe(403);
});

test("a tenant with the release gate off sees no search box and the API answers 404", async ({ actor }) => {
  const recruiter = await actor("recruiter", "/candidates");
  await expect(recruiter.getByRole("search", { name: "Candidates" })).toBeVisible();

  writeFlags((flags) => {
    flags["release.search.candidates"].targeting = { if: [{ in: [{ var: "tenant_id" }, [SEED_TENANT]] }, "off", null] };
  });
  await expect.poll(async () => (await recruiter.request.get("/api/tf/v1/candidate-search?q=nguyen")).status(), { timeout: 5_000, intervals: [250] }).toBe(404);
  await recruiter.reload();
  await expect(recruiter.getByRole("navigation", { name: "Main" })).toBeVisible();
  await expect(recruiter.getByRole("search")).toHaveCount(0);
});
