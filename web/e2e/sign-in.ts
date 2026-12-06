import { expect, type APIRequestContext } from "@playwright/test";

// Use the real authorization-code/PKCE flow and BFF session cookie. The hiring
// scenarios exercise workflow screens; authentication.spec.ts covers login UI.
export async function signIn(request: APIRequestContext, username: string) {
  const login = await request.get("/auth/login?returnTo=/api/tf/v1/me");
  expect(login.status()).toBe(200);
  const html = await login.text();
  const form = html.match(/<form\b[^>]*\bid="kc-form-login"[^>]*>/)?.[0];
  const action = form?.match(/\baction="([^"]+)"/)?.[1];
  expect(action, "Keycloak login form action").toBeTruthy();
  const target = new URL(action!.replaceAll("&amp;", "&"), login.url());
  expect(target.origin).toBe(new URL(login.url()).origin);

  const authenticated = await request.post(target.href, {
    form: {
      username: `${username}@talentflow.local`,
      password: process.env.DEMO_USER_PASSWORD ?? "dev-demo-password",
    },
  });
  expect(authenticated.status()).toBe(200);
  expect(new URL(authenticated.url()).pathname).toBe("/api/tf/v1/me");
  expect(await authenticated.json()).toMatchObject({ email: `${username}@talentflow.local` });
}
