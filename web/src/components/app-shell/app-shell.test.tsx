// @vitest-environment jsdom
import { cleanup, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { Actor, Role } from "@/lib/actor/actor";

import { ROLE_PERMISSIONS } from "../../../test/role-permissions";

import { AppShell } from "./app-shell";

vi.mock("next/navigation", () => ({ usePathname: () => "/", useRouter: () => ({ push: vi.fn() }) }));

function renderFor(role: Role, email: string | null = "demo@talentflow.local", webhooksEnabled = true, searchEnabled = true) {
  const actor: Actor = {
    userId: "u-1",
    email,
    displayName: "Demo User",
    tenantId: "t-1",
    tenantName: "TalentFlow Demo",
    role,
    permissions: ROLE_PERMISSIONS[role],
    features: { onboarding: false, search: searchEnabled, webhooks: { enabled: webhooksEnabled, deliveryPaused: false } },
  };
  render(<AppShell actor={actor}>content</AppShell>);
  return within(screen.getByRole("navigation", { name: "Main" }));
}

describe("AppShell", () => {
  it("shows the interviewer only the sections their role allows", () => {
    const nav = renderFor("interviewer");
    expect(nav.getAllByRole("link").map((link) => link.textContent)).toEqual(["Overview", "Interviews"]);
    expect(screen.getByText("Interviewer")).toBeInTheDocument();
    expect(screen.getByText("TalentFlow Demo")).toBeInTheDocument();
  });

  it("renders a sign-out form that posts to the logout route", () => {
    renderFor("tenant_admin");
    const button = screen.getByRole("button", { name: "Sign out" });
    const form = button.closest("form");
    expect(form).toHaveAttribute("action", "/auth/logout");
    expect(form).toHaveAttribute("method", "post");
    expect(screen.getByRole("link", { name: "Skip to content" })).toHaveAttribute("href", "#main");
  });

  it("links webhooks for the tenant admin only while the release gate is on", () => {
    expect(renderFor("tenant_admin").getByRole("link", { name: "Webhooks" })).toHaveAttribute("href", "/settings/webhooks");
    cleanup();
    expect(renderFor("tenant_admin", "demo@talentflow.local", false).queryByRole("link", { name: "Webhooks" })).not.toBeInTheDocument();
  });

  it("shows the header search box to tenant:read roles while the release gate is on", () => {
    for (const role of ["tenant_admin", "recruiter", "hiring_manager", "auditor"] as const) {
      renderFor(role);
      expect(screen.getByRole("search", { name: "Candidates" })).toBeInTheDocument();
      expect(screen.getByRole("searchbox", { name: "Search candidates" })).not.toHaveAttribute("name");
      cleanup();
    }
  });

  it("hides the header search box from interviewers and when the release gate is off", () => {
    renderFor("interviewer");
    expect(screen.queryByRole("search")).not.toBeInTheDocument();
    cleanup();
    renderFor("recruiter", "demo@talentflow.local", true, false);
    expect(screen.queryByRole("search")).not.toBeInTheDocument();
  });

  it("omits the email line when the API has no email for the user", () => {
    renderFor("recruiter", null);
    expect(screen.queryByText("demo@talentflow.local")).not.toBeInTheDocument();
    expect(screen.getByText("Demo User")).toBeInTheDocument();
  });
});
