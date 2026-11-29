// @vitest-environment jsdom
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { apiProblem, CASE, fakeDetailBackend, onboardingSaga, sagaStep } from "../../../test/candidate-detail-fake";
import { ROLE_PERMISSIONS } from "../../../test/role-permissions";
import { CandidateDetail } from "./candidate-detail";
import { OnboardingPanel, POLL_INTERVAL_MS, START_WAIT_POLLS } from "./onboarding-panel";

vi.mock("sonner", () => ({ toast: { error: vi.fn(), success: vi.fn() } }));
vi.mock("next/link", () => ({
  default: ({ href, children, ...rest }: { href: string; children: React.ReactNode }) => (
    <a href={href} {...rest}>
      {children}
    </a>
  ),
}));

type Options = Parameters<typeof fakeDetailBackend>[0];

function panel() {
  return document.querySelector<HTMLElement>('section[data-panel="onboarding"]');
}

async function renderPanel(options: Omit<Options, "permissions"> = {}, { featureEnabled = true, hired = true } = {}) {
  const backend = fakeDetailBackend({ permissions: ROLE_PERMISSIONS.tenant_admin, ...options });
  render(<OnboardingPanel api={backend.api} candidateCaseId={CASE.id} featureEnabled={featureEnabled} hired={hired} />);
  await waitFor(() => expect(document.querySelector('[aria-busy="true"]')).toBeNull());
  return backend;
}

function onboardingRequests(backend: ReturnType<typeof fakeDetailBackend>) {
  return backend.requests.filter((request) => /onboarding/.test(new URL(request.url).pathname));
}

const COMPENSATED = onboardingSaga({
  status: "compensated",
  finished_at: "2026-11-21T12:09:00Z",
  steps: [
    sagaStep("create_employee", { compensation_status: "done" }),
    sagaStep("provision_account", { status: "failed", attempts: 5, last_error: "DirectoryUnavailable", completed_at: null }),
    sagaStep("schedule_tasks", { status: "not_run", attempts: 0, completed_at: null }),
    sagaStep("notify", { status: "not_run", attempts: 0, completed_at: null }),
  ],
  tasks: [],
  actions: { can_retry: true, can_cancel: false },
});

afterEach(() => vi.useRealTimers());

describe("OnboardingPanel", () => {
  it("shows every step as succeeded with the scheduled tasks after a completed saga (AC1)", async () => {
    await renderPanel({ saga: onboardingSaga() });
    const view = within(panel()!);
    expect(view.getByLabelText("Onboarding status: Completed")).toBeInTheDocument();
    const steps = within(view.getByRole("list", { name: "Onboarding steps" })).getAllByRole("listitem");
    expect(steps.map((step) => step.getAttribute("aria-label"))).toEqual([
      "Create employee record: Succeeded",
      "Provision account: Succeeded",
      "Schedule day-1 tasks: Succeeded",
      "Notify the team: Succeeded",
    ]);
    const tasks = within(view.getByRole("list", { name: "Onboarding tasks" })).getAllByRole("listitem");
    expect(tasks[0]).toHaveTextContent("Prepare laptop");
    expect(tasks[0]).toHaveTextContent("Due Dec 14, 2026");
    expect(view.getByText("Dec 14, 2026", { selector: "dl time" })).toBeInTheDocument();
  });

  it("shows attempts, the error class, the undo state and the warning without personal data", async () => {
    await renderPanel({ saga: { ...COMPENSATED, warning: null } });
    const view = within(panel()!);
    expect(view.getByLabelText("Onboarding status: Undone")).toBeInTheDocument();
    expect(view.getByLabelText("Create employee record: Succeeded, Undone")).toBeInTheDocument();
    const failed = view.getByLabelText("Provision account: Failed");
    expect(failed).toHaveTextContent("Attempts5");
    expect(within(failed).getByText("DirectoryUnavailable")).toBeInTheDocument();
    expect(view.getByText("No tasks scheduled yet.")).toBeInTheDocument();
    expect(panel()!.textContent).not.toMatch(new RegExp(`${CASE.first_name}|${CASE.last_name}|${CASE.email}`));
  });

  it("names the failed undo step after compensation_failed (AC7)", async () => {
    await renderPanel({
      saga: onboardingSaga({
        status: "compensation_failed",
        steps: [sagaStep("create_employee", { compensation_status: "failed", last_error: "HrisUnavailable" })],
      }),
    });
    expect(screen.getByLabelText("Create employee record: Succeeded, Undo failed")).toBeInTheDocument();
    expect(screen.getByText(/must clean up manually/)).toBeInTheDocument();
  });

  it("explains a completed-with-warnings outcome", async () => {
    await renderPanel({ saga: onboardingSaga({ status: "completed_with_warnings", warning: "notify_exhausted" }) });
    expect(screen.getByText(/notification email could not be sent/)).toBeInTheDocument();
  });

  describe("feature gate (AC9)", () => {
    async function renderDetail(options: Omit<Options, "permissions">, onboarding: boolean) {
      const backend = fakeDetailBackend({ permissions: ROLE_PERMISSIONS.recruiter, ...options });
      render(
        <CandidateDetail
          api={backend.api}
          candidateCaseId={CASE.id}
          currentUserId="user-me"
          permissions={{ attachments: false, audit: false, retention: false }}
          features={{ onboarding }}
        />,
      );
      await waitFor(() => expect(document.querySelectorAll('[aria-busy="true"]')).toHaveLength(0));
      return backend;
    }

    it("hides the panel when the feature is off and the case has no saga", async () => {
      const backend = await renderDetail({ candidate: { ...CASE, stage: "hired" } }, false);
      expect(screen.getByRole("heading", { level: 1, name: "Ada Lovelace" })).toBeInTheDocument();
      expect(onboardingRequests(backend)).toHaveLength(1);
      expect(panel()).toBeNull();
    });

    it("keeps an existing saga's history visible when the feature is off", async () => {
      await renderDetail({ candidate: { ...CASE, stage: "hired" }, saga: onboardingSaga() }, false);
      expect(within(panel()!).getByLabelText("Onboarding status: Completed")).toBeInTheDocument();
    });

    it("explains when onboarding starts while the feature is on and the case is not hired", async () => {
      await renderDetail({}, true);
      expect(within(panel()!).getByText("Onboarding starts when the candidate is hired.")).toBeInTheDocument();
    });
  });

  it("polls after a hire until the saga appears, then while it runs", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const backend = await renderPanel();
    expect(screen.getByText(/Onboarding is starting/)).toBeInTheDocument();
    backend.setSaga(onboardingSaga({ status: "running", finished_at: null, steps: [sagaStep("create_employee", { status: "in_flight", completed_at: null })] }));
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    expect(await screen.findByLabelText("Onboarding status: Running")).toBeInTheDocument();
    backend.setSaga(onboardingSaga());
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    expect(await screen.findByLabelText("Onboarding status: Completed")).toBeInTheDocument();
    const polls = onboardingRequests(backend).length;
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 3));
    expect(onboardingRequests(backend)).toHaveLength(polls);
  });

  it("stops waiting for a saga that never starts and offers a manual refresh", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const backend = await renderPanel();
    for (let poll = 0; poll < START_WAIT_POLLS; poll++) await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS));
    expect(await screen.findByText("No onboarding was started for this hire.")).toBeInTheDocument();
    expect(screen.queryByText(/Onboarding is starting/)).not.toBeInTheDocument();
    const reads = onboardingRequests(backend).length;
    expect(reads).toBe(START_WAIT_POLLS + 1);
    await act(() => vi.advanceTimersByTimeAsync(POLL_INTERVAL_MS * 5));
    expect(onboardingRequests(backend)).toHaveLength(reads);

    backend.setSaga(onboardingSaga());
    await userEvent.click(within(panel()!).getByRole("button", { name: "Refresh" }));
    expect(await screen.findByLabelText("Onboarding status: Completed")).toBeInTheDocument();
  });

  it("shows a retryable error", async () => {
    await renderPanel({ override: () => apiProblem(503, "service-unavailable", "Down for a moment") });
    expect(within(panel()!).getByRole("alert")).toHaveTextContent("Down for a moment");
    expect(within(panel()!).getByRole("button", { name: "Retry" })).toBeInTheDocument();
  });

  it("shows no access when the API refuses the read", async () => {
    await renderPanel({ override: () => apiProblem(403, "forbidden", "Forbidden") });
    expect(within(panel()!).getByText(/can't view onboarding/)).toBeInTheDocument();
  });

  describe("admin actions (AC10)", () => {
    it("renders no controls for a recruiter, whose actions are both false", async () => {
      await renderPanel({ saga: { ...COMPENSATED, actions: { can_retry: false, can_cancel: false } } });
      expect(within(panel()!).queryByRole("button", { name: /Retry onboarding|Cancel onboarding/ })).not.toBeInTheDocument();
    });

    it("renders only the controls the server's actions allow", async () => {
      await renderPanel({ saga: onboardingSaga({ status: "running", actions: { can_retry: false, can_cancel: true } }) });
      expect(screen.getByRole("button", { name: "Cancel onboarding" })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Retry onboarding" })).not.toBeInTheDocument();
    });

    it("retries with If-Match and an Idempotency-Key, then shows the new attempt", async () => {
      const backend = await renderPanel({ saga: COMPENSATED, manageOnboarding: true });
      await userEvent.click(screen.getByRole("button", { name: "Retry onboarding" }));
      expect(await screen.findByRole("status")).toHaveTextContent("Onboarding restarted from the first step.");
      const post = backend.requests.find((request) => request.method === "POST")!;
      expect(new URL(post.url).pathname).toBe("/v1/onboarding-sagas/saga-1/retry");
      expect(post.headers.get("if-match")).toBe('"9"');
      expect(post.headers.get("idempotency-key")).toMatch(/^[0-9a-f-]{36}$/);
      expect(screen.getByLabelText("Onboarding status: Running")).toBeInTheDocument();
      expect(screen.getByText("Attempt 2")).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Retry onboarding" })).not.toBeInTheDocument();
    });

    it("asks for confirmation, then cancels a running saga", async () => {
      const backend = await renderPanel({
        saga: onboardingSaga({ status: "running", finished_at: null, actions: { can_retry: false, can_cancel: true } }),
        manageOnboarding: true,
      });
      await userEvent.click(screen.getByRole("button", { name: "Cancel onboarding" }));
      const confirm = screen.getByRole("alertdialog", { name: "Cancel onboarding?" });
      await userEvent.click(within(confirm).getByRole("button", { name: "Keep onboarding" }));
      expect(backend.requests.filter((request) => request.method === "POST")).toHaveLength(0);
      await userEvent.click(screen.getByRole("button", { name: "Cancel onboarding" }));
      await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Cancel onboarding" }));
      expect(await screen.findByRole("status")).toHaveTextContent("Onboarding cancelled.");
      const post = backend.requests.find((request) => request.method === "POST")!;
      expect(new URL(post.url).pathname).toBe("/v1/onboarding-sagas/saga-1/cancel");
      expect(post.headers.get("if-match")).toBe('"9"');
      expect(post.headers.get("idempotency-key")).toBeTruthy();
      expect(screen.getByLabelText("Onboarding status: Undoing completed steps")).toBeInTheDocument();
    });

    it("explains a stale version (412) and shows the refreshed saga", async () => {
      const backend = await renderPanel({ saga: COMPENSATED, manageOnboarding: true });
      backend.setSaga({ ...COMPENSATED, version: 10 });
      await userEvent.click(screen.getByRole("button", { name: "Retry onboarding" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/Someone else changed this onboarding before your retry was applied/);
      await waitFor(() => expect(onboardingRequests(backend).filter((request) => request.method === "GET")).toHaveLength(2));
      expect(screen.getByLabelText("Onboarding status: Undone")).toBeInTheDocument();
    });

    it("explains a wrong state (409) with the server's current status", async () => {
      const backend = await renderPanel({ saga: COMPENSATED, manageOnboarding: true });
      backend.setSaga({ ...COMPENSATED, status: "cancelled", actions: { can_retry: false, can_cancel: false } });
      await userEvent.click(screen.getByRole("button", { name: "Retry onboarding" }));
      expect(await screen.findByRole("alert")).toHaveTextContent("This onboarding can't be retried: it is now cancelled.");
      await waitFor(() => expect(screen.getByLabelText("Onboarding status: Cancelled")).toBeInTheDocument());
      expect(screen.queryByRole("button", { name: "Retry onboarding" })).not.toBeInTheDocument();
    });

    it("explains that the feature is off when an action is refused with feature-disabled", async () => {
      await renderPanel({ saga: COMPENSATED, manageOnboarding: true, onboardingEnabled: false });
      await userEvent.click(screen.getByRole("button", { name: "Retry onboarding" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/Onboarding is turned off for your organization/);
    });

    it("shows the server's refusal when the role cannot manage onboarding", async () => {
      await renderPanel({ saga: COMPENSATED, manageOnboarding: false });
      await userEvent.click(screen.getByRole("button", { name: "Retry onboarding" }));
      expect(await screen.findByRole("alert")).toHaveTextContent(/You don't have access/);
    });
  });
});
