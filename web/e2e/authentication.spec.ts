import { test as browserTest } from "@playwright/test";

import { expect, test } from "./fixtures";

browserTest("a demo recruiter signs in through the Keycloak browser form", async ({ page, baseURL }) => {
  await page.goto("/auth/login?returnTo=/interviews");
  await page.getByLabel("Username or email").fill("recruiter@talentflow.local");
  await page.getByLabel("Password", { exact: true }).fill(process.env.DEMO_USER_PASSWORD ?? "dev-demo-password");
  await page.getByRole("button", { name: "Sign In", exact: true }).click();
  await expect(page).toHaveURL(`${baseURL}/interviews`);
  const me = await page.request.get("/api/tf/v1/me");
  expect(me.status()).toBe(200);
  expect(await me.json()).toMatchObject({ email: "recruiter@talentflow.local", role: "recruiter" });
});

test("actor setup keeps each role and the second recruiter in independent sessions", async ({ actor }) => {
  const identities = [
    ["recruiter", "recruiter", "recruiter"],
    ["interviewer", "interviewer", "interviewer"],
    ["manager", "manager", "hiring_manager"],
    ["admin", "admin", "tenant_admin"],
    ["other-recruiter", "recruiter", "recruiter"],
  ] as const;
  const sessions = new Set<string>();
  for (const [role, username, expectedRole] of identities) {
    const page = await actor(role);
    const me = await page.request.get("/api/tf/v1/me");
    expect(me.status()).toBe(200);
    expect(await me.json()).toMatchObject({ email: `${username}@talentflow.local`, role: expectedRole });
    const cookie = (await page.context().cookies()).find((cookie) => cookie.name === "tf_session");
    expect(cookie !== undefined, `Session cookie for ${role}`).toBe(true);
    sessions.add(cookie!.value);
  }
  expect(sessions.size).toBe(identities.length);

  const recruiter = await actor("recruiter");
  await recruiter.context().clearCookies();
  expect((await recruiter.request.get("/api/tf/v1/me")).status()).toBe(401);
  const other = await actor("other-recruiter");
  expect((await other.request.get("/api/tf/v1/me")).status()).toBe(200);
});
