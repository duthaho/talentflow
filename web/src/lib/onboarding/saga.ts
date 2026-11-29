import type { components } from "@/lib/api/schema";

export type OnboardingSaga = components["schemas"]["OnboardingSaga"];
export type OnboardingStep = components["schemas"]["StepResponse"];
export type OnboardingTask = components["schemas"]["TaskResponse"];
export type SagaStatus = OnboardingSaga["status"];
export type SagaAction = "retry" | "cancel";

export const SAGA_STATUS_LABELS: Record<SagaStatus, string> = {
  running: "Running",
  compensating: "Undoing completed steps",
  compensated: "Undone",
  completed: "Completed",
  completed_with_warnings: "Completed with warnings",
  cancelled: "Cancelled",
  compensation_failed: "Cleanup failed",
};

export const STEP_LABELS: Record<OnboardingStep["step"], string> = {
  create_employee: "Create employee record",
  provision_account: "Provision account",
  schedule_tasks: "Schedule day-1 tasks",
  notify: "Notify the team",
};

export const STEP_STATUS_LABELS: Record<OnboardingStep["status"], string> = {
  pending: "Pending",
  in_flight: "In progress",
  retry_wait: "Waiting to retry",
  succeeded: "Succeeded",
  failed: "Failed",
  skipped: "Skipped",
  not_run: "Not run",
};

export const COMPENSATION_STATUS_LABELS: Record<NonNullable<OnboardingStep["compensation_status"]>, string> = {
  pending: "Undo pending",
  in_flight: "Undoing",
  retry_wait: "Undo waiting to retry",
  done: "Undone",
  failed: "Undo failed",
};

export const WARNING_LABELS: Record<NonNullable<OnboardingSaga["warning"]>, string> = {
  notify_exhausted: "The notification email could not be sent. Employee record, account and tasks are kept.",
  no_recipients: "No one was available to notify. Employee record, account and tasks are kept.",
  candidate_erased: "The candidate's data was erased, so no notification was sent.",
};

export const ACTION_LABELS: Record<SagaAction, { verb: string; done: string }> = {
  retry: { verb: "retry", done: "Onboarding restarted from the first step." },
  cancel: { verb: "cancel", done: "Onboarding cancelled. Completed steps are being undone." },
};

const ACTIVE: readonly SagaStatus[] = ["running", "compensating"];

export function isActive(status: SagaStatus): boolean {
  return ACTIVE.includes(status);
}

export function statusTone(status: SagaStatus): "default" | "secondary" | "destructive" | "outline" {
  if (status === "completed") return "default";
  if (status === "compensation_failed") return "destructive";
  if (isActive(status)) return "secondary";
  return "outline";
}

function isoDate(date: Date): string {
  return date.toISOString().slice(0, 10);
}

// Mirror of validate_start_date in app/modules/candidates/domain/start_date.py, used for hints only.
export function startDateBounds(now: Date): { min: string; max: string } {
  const today = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  const max = new Date(today);
  max.setUTCDate(max.getUTCDate() + 365);
  return { min: isoDate(today), max: isoDate(max) };
}

export function formatDate(value: string): string {
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en", { dateStyle: "medium", timeZone: "UTC" }).format(date);
}
