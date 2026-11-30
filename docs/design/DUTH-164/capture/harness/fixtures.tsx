"use client";

import { useMemo } from "react";

import { CandidateDetail } from "@/components/candidate-detail/candidate-detail";
import { OffersWorkspace } from "@/components/offers/offers-workspace";
import { PipelineBoard } from "@/components/pipeline/pipeline-board";
import { PipelineReportView } from "@/components/reports/pipeline-report-view";
import { createApiClient } from "@/lib/api/client";
import { createOffersApi } from "@/lib/offers/contract";

const REQ = "5d1c0e7a-2b44-4c1a-9f0e-0000000000a1";
const CASE = "c0a8f1e2-0001-4f6b-8a10-000000000001";
const ME = "00000000-0000-4000-8000-000000000012";
const MANAGER = "00000000-0000-4000-8000-000000000013";

// Fictional people only: the names come from the prototype seed list and every address is @example.test.
const PEOPLE: [string, string, string, number][] = [
  ["Mai Linh", "Tran", "screening", 2],
  ["Sam", "Kowalski", "applied", 1],
  ["Lena", "Fischer", "applied", 1],
  ["Jonas", "Weber", "screening", 1],
  ["Amara", "Okafor", "interviewing", 3],
  ["Tomás", "Rivera", "interviewing", 3],
  ["Diego", "Alvarez", "offer_pending_approval", 4],
  ["Priya", "Raman", "offer_approved", 5],
  ["Noor", "Haddad", "hired", 6],
  ["Kenji", "Mori", "rejected", 2],
];

const CANDIDATES = PEOPLE.map(([first, last, stage, version], index) => ({
  id: index === 0 ? CASE : `c0a8f1e2-00${String(index + 1).padStart(2, "0")}-4f6b-8a10-0000000000${String(index + 1).padStart(2, "0")}`,
  requisition_id: REQ,
  first_name: first,
  last_name: last,
  email: `${first.split(" ")[0].toLowerCase()}.${last.toLowerCase()}@example.test`.normalize("NFD").replace(/[\u0300-\u036f]/g, ""),
  stage,
  version,
  source: index % 3 === 0 ? "careers" : "staff",
  created_at: `2026-11-${String(10 + index).padStart(2, "0")}T09:00:00Z`,
}));

const EVENTS = [
  ["e5", "candidate_case.stage_transitioned", ME, "2026-11-28T14:02:00Z", { from_stage: "applied", to_stage: "screening", version: 2 }],
  ["e4", "attachment.uploaded", ME, "2026-11-27T10:41:00Z", { document_type: "resume", filename: "cv.pdf" }],
  ["e3", "interview.scheduled", MANAGER, "2026-11-26T16:20:00Z", {}],
  ["e2", "candidate_case.created", ME, "2026-11-25T09:12:00Z", { source: "careers" }],
].map(([id, action, actor, at, metadata]) => ({
  id,
  action,
  aggregate_type: "candidate_case",
  aggregate_id: CASE,
  actor_id: actor,
  occurred_at: at,
  metadata,
}));

const OFFERS = [
  { id: "of-1", who: 6, title: "Senior Platform Engineer", salary: 92000, status: "pending_approval", step: 1, version: 1, decisions: [] },
  {
    id: "of-2",
    who: 7,
    title: "Senior Platform Engineer",
    salary: 95000,
    status: "approved",
    step: 2,
    version: 3,
    decisions: [
      { step: 1, decision: "approved", actor_id: MANAGER, decided_at: "2026-11-26T09:00:00Z", reason: null },
      { step: 2, decision: "approved", actor_id: ME, decided_at: "2026-11-26T15:30:00Z", reason: null },
    ],
  },
  {
    id: "of-3",
    who: 5,
    title: "Platform Engineer",
    salary: 99000,
    status: "pending_approval",
    step: 2,
    version: 2,
    decisions: [{ step: 1, decision: "approved", actor_id: MANAGER, decided_at: "2026-11-28T11:00:00Z", reason: null }],
  },
].map((offer) => ({
  id: offer.id,
  candidate_case_id: CANDIDATES[offer.who].id,
  title: offer.title,
  annual_salary: offer.salary,
  currency: "EUR",
  status: offer.status,
  approval_step: offer.step,
  version: offer.version,
  decisions: offer.decisions,
  awaiting_role: offer.status === "pending_approval" ? (offer.step === 1 ? "hiring_manager" : "tenant_admin") : null,
  can_decide: offer.status === "pending_approval" && offer.step === 2,
}));

function fixtureFetch(input: RequestInfo | URL): Promise<Response> {
  const request = input as Request;
  const url = new URL(request.url);
  const path = url.pathname;
  const q = url.searchParams;
  const json = (body: unknown) => Promise.resolve(Response.json(body));
  if (path === "/v1/requisitions") return json({ items: [{ id: REQ, title: "Senior Platform Engineer", department: "Platform" }], next_cursor: null, total: 1 });
  if (path === "/v1/candidate-cases") {
    const items = CANDIDATES.filter((c) => c.stage === q.get("stage"));
    return json({ items, next_cursor: null, total: items.length });
  }
  if (path === "/v1/offers") {
    let items = OFFERS;
    if (q.get("awaiting") === "me") items = items.filter((o) => o.can_decide);
    if (q.get("status")) items = items.filter((o) => o.status === q.get("status"));
    return json({ items: items.map(({ decisions: _d, ...rest }) => (void _d, rest)), next_cursor: null, total: items.length });
  }
  const offer = path.match(/^\/v1\/offers\/([^/]+)$/);
  if (offer) return json(OFFERS.find((o) => o.id === offer[1]));
  if (path === "/v1/attachment-policy") return json({ max_bytes: 5242880, allowed_content_types: ["application/pdf"] });
  if (path === "/v1/retention-policy") return json({ retention_days: 365 });
  const detail = path.match(/^\/v1\/candidate-cases\/([^/]+)(\/.*)?$/);
  if (detail) {
    const item = CANDIDATES.find((c) => c.id === detail[1]);
    const rest = detail[2] ?? "";
    if (rest === "") return json(item);
    if (rest === "/audit-events") return json({ items: EVENTS, next_cursor: null });
    if (rest === "/attachments")
      return json([{ id: "att-1", document_type: "resume", filename: "cv.pdf", content_type: "application/pdf", size_bytes: 184320, sha256: "0".repeat(64), created_at: "2026-11-27T10:41:00Z" }]);
    if (rest === "/legal-hold") return json({ held: false, reason: null, placed_at: null, placed_by: null });
  }
  return Promise.resolve(Response.json({ type: "about:blank", title: "Not Found", status: 404 }, { status: 404 }));
}

const REPORT = {
  candidates: { total: 10, by_stage: { applied: 2, screening: 2, interviewing: 2, offer_pending_approval: 1, offer_approved: 1, hired: 1, rejected: 1 } },
  offers: { total: 3, by_status: { pending_approval: 2, approved: 1 } },
  interviews: { scheduled_total: 6, feedback_submitted_total: 5 },
};

export function Fixture({ screen }: { screen: string }) {
  const api = useMemo(() => createApiClient({ baseUrl: "http://fixture.test", fetch: fixtureFetch as typeof fetch }), []);
  const offersApi = useMemo(() => createOffersApi({ baseUrl: "http://fixture.test", fetch: fixtureFetch as typeof fetch }), []);
  if (screen === "board")
    return <PipelineBoard api={api} initialRequisitionId={REQ} permissions={{ transition: true, createCandidate: true, createRequisition: true }} />;
  if (screen === "candidate")
    return (
      <CandidateDetail
        api={api}
        candidateCaseId={CASE}
        currentUserId={ME}
        permissions={{ attachments: true, audit: true, retention: true }}
        features={{ onboarding: false }}
      />
    );
  if (screen === "offers") return <OffersWorkspace api={offersApi} currentUserId={ME} canCreate initialOfferId="of-3" />;
  if (screen === "reports") return <PipelineReportView result={{ ok: true, data: REPORT } as Parameters<typeof PipelineReportView>[0]["result"]} />;
  return null;
}
