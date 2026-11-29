import { vi } from "vitest";

import type { Permission } from "@/lib/actor/actor";
import { createApiClient } from "@/lib/api/client";
import { PROBLEM_TYPE_BASE } from "@/lib/api/problem";
import type { Attachment, AttachmentPolicy, CandidateCaseDetail, CaseAuditEvent, LegalHold } from "@/lib/candidates/detail";
import type { OnboardingSaga, OnboardingStep } from "@/lib/onboarding/saga";

// In-memory stand-in for the DUTH-110 read routes and the attachment routes, enforcing the same
// permission per route as app/api/*_router.py so the panels' 403 states can be exercised.
export const PDF = "application/pdf";
export const DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document";

export const CASE: CandidateCaseDetail = {
  id: "case-1",
  requisition_id: "req-1",
  first_name: "Ada",
  last_name: "Lovelace",
  email: "ada@example.test",
  stage: "screening",
  version: 2,
  source: "staff",
  created_at: "2026-11-20T09:00:00Z",
};

export function auditEvent(id: string, overrides: Partial<CaseAuditEvent> = {}): CaseAuditEvent {
  return {
    id,
    action: "candidate_case.stage_transitioned",
    aggregate_type: "candidate_case",
    aggregate_id: CASE.id,
    actor_id: "user-me",
    occurred_at: "2026-11-21T10:15:00Z",
    metadata: { from_stage: "applied", to_stage: "screening", version: 2 },
    ...overrides,
  };
}

export function attachment(id: string, overrides: Partial<Attachment> = {}): Attachment {
  return {
    id,
    document_type: "resume",
    filename: `${id}.pdf`,
    content_type: PDF,
    size_bytes: 2048,
    sha256: "0".repeat(64),
    created_at: "2026-11-21T11:00:00Z",
    ...overrides,
  };
}

const STEP_NAMES: OnboardingStep["step"][] = ["create_employee", "provision_account", "schedule_tasks", "notify"];

export function sagaStep(step: OnboardingStep["step"], overrides: Partial<OnboardingStep> = {}): OnboardingStep {
  return {
    step,
    status: "succeeded",
    attempts: 1,
    last_error: null,
    next_attempt_at: null,
    completed_at: "2026-11-21T12:00:05Z",
    compensation_status: null,
    ...overrides,
  };
}

export function onboardingSaga(overrides: Partial<OnboardingSaga> = {}): OnboardingSaga {
  return {
    id: "saga-1",
    candidate_case_id: CASE.id,
    status: "completed",
    attempt: 1,
    version: 9,
    start_date: "2026-12-14",
    started_at: "2026-11-21T12:00:00Z",
    finished_at: "2026-11-21T12:00:20Z",
    warning: null,
    steps: STEP_NAMES.map((step) => sagaStep(step)),
    tasks: [
      { key: "laptop", title: "Prepare laptop", due_date: "2026-12-14", status: "scheduled" },
      { key: "accounts", title: "Activate accounts", due_date: "2026-12-14", status: "scheduled" },
    ],
    actions: { can_retry: false, can_cancel: false },
    ...overrides,
  };
}

function problem(status: number, slug: string, detail: string, extra: Record<string, unknown> = {}) {
  return Response.json(
    { type: `${PROBLEM_TYPE_BASE}${slug}`, title: slug, status, detail, correlation_id: "corr-1", ...extra },
    { status, headers: { "content-type": "application/problem+json" } },
  );
}

type Handler = (request: Request) => Response | Promise<Response> | undefined;

export function fakeDetailBackend({
  permissions,
  candidate = CASE,
  attachments = [],
  events = [],
  hold = { held: false, reason: null, placed_at: null, placed_by: null },
  retentionDays = 90,
  policy = { max_bytes: 1024, allowed_content_types: [DOCX, PDF] },
  saga = null,
  manageOnboarding = false,
  onboardingEnabled = true,
  override,
}: {
  permissions: Permission[];
  candidate?: CandidateCaseDetail | null;
  attachments?: Attachment[];
  events?: CaseAuditEvent[];
  hold?: LegalHold;
  retentionDays?: number | null;
  policy?: AttachmentPolicy;
  saga?: OnboardingSaga | null;
  manageOnboarding?: boolean;
  onboardingEnabled?: boolean;
  override?: Handler;
}) {
  const files = [...attachments];
  let current = saga;
  const requests: Request[] = [];
  const allowed = (permission: Permission) => permissions.includes(permission);
  const caseFor = (id: string) => (candidate && candidate.id === id ? candidate : null);

  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const request = input as Request;
    requests.push(request.clone());
    const overridden = await override?.(request.clone());
    if (overridden) return overridden;
    const url = new URL(request.url);
    const path = url.pathname;

    if (request.method === "GET" && path === "/v1/attachment-policy") {
      return allowed("tenant:read") ? Response.json(policy) : problem(403, "forbidden", "Forbidden");
    }
    if (request.method === "GET" && path === "/v1/retention-policy") {
      return allowed("retention:manage") ? Response.json({ retention_days: retentionDays }) : problem(403, "forbidden", "Forbidden");
    }

    const action = path.match(/^\/v1\/onboarding-sagas\/([^/]+)\/(retry|cancel)$/);
    if (request.method === "POST" && action) return sagaAction(request, action[1], action[2] as "retry" | "cancel");

    const match = path.match(/^\/v1\/candidate-cases\/([^/]+)(\/.*)?$/);
    if (!match) return problem(404, "not-found", `No fake for ${request.method} ${path}`);
    const [, id, rest = ""] = match;
    const required: Record<string, Permission> = {
      "": "tenant:read",
      "/attachments": "candidate:attachment",
      "/audit-events": "audit:read",
      "/legal-hold": "retention:manage",
      "/onboarding": "tenant:read",
    };
    const permission = required[rest];
    if (!permission) return problem(404, "not-found", `No fake for ${request.method} ${path}`);
    if (!allowed(permission)) return problem(403, "forbidden", "Forbidden");
    const item = caseFor(id);
    if (!item) return problem(404, "not-found", "Candidate case not found");

    if (request.method === "GET" && rest === "") return Response.json(item);
    if (request.method === "GET" && rest === "/legal-hold") return Response.json(hold);
    if (request.method === "GET" && rest === "/onboarding") {
      return current ? Response.json(current, { headers: { etag: `"${current.version}"` } }) : problem(404, "not-found", "Onboarding saga not found");
    }
    if (request.method === "GET" && rest === "/attachments") return Response.json(files);
    if (request.method === "GET" && rest === "/audit-events") {
      const cursor = url.searchParams.get("cursor");
      const limit = Number(url.searchParams.get("limit") ?? 25);
      const start = cursor ? events.findIndex((event) => event.id === cursor) + 1 : 0;
      const page = events.slice(start, start + limit);
      const next = start + limit < events.length ? page.at(-1)!.id : null;
      return Response.json({ items: page, next_cursor: next });
    }
    if (request.method === "POST" && rest === "/attachments") {
      const form = await request.formData();
      const file = form.get("file") as File;
      const created = attachment(`att-${files.length + 1}`, {
        filename: file.name,
        content_type: file.type,
        size_bytes: file.size,
        document_type: String(form.get("document_type")),
      });
      files.push(created);
      return Response.json(created, { status: 201 });
    }
    return problem(404, "not-found", `No fake for ${request.method} ${path}`);
  });

  // Error order and state rules follow app/api/onboarding_router.py.
  function sagaAction(request: Request, id: string, kind: "retry" | "cancel") {
    if (!manageOnboarding) return problem(403, "forbidden", "Actor does not have the required permission");
    if (!current || current.id !== id) return problem(404, "not-found", "Onboarding saga not found");
    if (!onboardingEnabled) return problem(403, "feature-disabled", "Onboarding is disabled for this tenant", { feature: "onboarding" });
    const precondition = request.headers.get("if-match");
    if (!precondition) return problem(428, "precondition-required", "Supply If-Match");
    if (precondition !== `"${current.version}"`) return problem(412, "precondition-failed", "Stale version", { current_version: current.version });
    const allowed = kind === "retry" ? current.status === "compensated" : current.status === "running" && current.actions.can_cancel;
    if (!allowed) return problem(409, "conflict", "Saga state does not allow this action", { current_status: current.status });
    current =
      kind === "retry"
        ? onboardingSaga({
            id: current.id,
            status: "running",
            attempt: current.attempt + 1,
            version: current.version + 1,
            finished_at: null,
            steps: STEP_NAMES.map((step) => sagaStep(step, { status: "pending", attempts: 0, completed_at: null })),
            tasks: [],
            actions: { can_retry: false, can_cancel: true },
          })
        : { ...current, status: "compensating", version: current.version + 1, actions: { can_retry: false, can_cancel: false } };
    return Response.json(current, { status: 202, headers: { etag: `"${current.version}"` } });
  }

  return {
    api: createApiClient({ baseUrl: "http://api.test", fetch: fetchMock }),
    requests,
    fetchMock,
    setSaga: (next: OnboardingSaga | null) => {
      current = next;
    },
  };
}

export function apiProblem(status: number, slug: string, detail: string) {
  return problem(status, slug, detail);
}
