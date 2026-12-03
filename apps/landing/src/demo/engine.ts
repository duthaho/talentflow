import rules from "./rules.json";

export type Stage = keyof typeof rules.allowed_transitions;
export type Rule = keyof typeof rules.messages;

export type Candidate = {
  id: string;
  name: string;
  stage: Stage;
  approvedOffer: boolean;
  version: number;
};

export type Refusal = { ok: false; status: 422; rule: Rule; detail: string };

export type AuditEntry = {
  action: "candidate_case.stage_transitioned";
  aggregate_type: "candidate_case";
  aggregate_id: string;
  actor_id: string;
  correlation_id: string;
  occurred_at: string;
  metadata: { from_stage: Stage; to_stage: Stage; version: number };
};

export type Envelope = Record<string, unknown> & { data: Record<string, string | number> };

export type Move = {
  candidate: Candidate;
  from: Stage;
  to: Stage;
  previousVersion: number;
  audit: AuditEntry;
  envelope: Envelope;
};

export type Accepted = { ok: true; move: Move };

export type DemoState = { candidates: readonly Candidate[]; moves: readonly Move[]; clock: number; sequence: number };

export const STAGES = rules.stages as readonly Stage[];
export const TENANT_ID = "7f3c1a20-5b6e-4d0a-9c11-2e8f00a1b001";
const ACTOR_ID = "00000000-0000-4000-8000-000000000012";
const START = Date.parse("2026-11-30T09:00:00Z");

// Fictional people from the fixed demo seed list.
export const SEED: readonly Candidate[] = [
  { id: "c0a8f1e2-0001-4f6b-8a10-000000000001", name: "Mai Linh Tran", stage: "applied", approvedOffer: false, version: 1 },
  { id: "c0a8f1e2-0002-4f6b-8a10-000000000002", name: "Sam Kowalski", stage: "applied", approvedOffer: false, version: 1 },
  { id: "c0a8f1e2-0004-4f6b-8a10-000000000004", name: "Jonas Weber", stage: "screening", approvedOffer: false, version: 2 },
  { id: "c0a8f1e2-0005-4f6b-8a10-000000000005", name: "Amara Okafor", stage: "interviewing", approvedOffer: false, version: 3 },
  { id: "c0a8f1e2-0007-4f6b-8a10-000000000007", name: "Diego Alvarez", stage: "offer_pending_approval", approvedOffer: false, version: 4 },
  { id: "c0a8f1e2-0008-4f6b-8a10-000000000008", name: "Priya Raman", stage: "offer_approved", approvedOffer: true, version: 5 },
  { id: "c0a8f1e2-0009-4f6b-8a10-000000000009", name: "Noor Haddad", stage: "hired", approvedOffer: true, version: 6 },
];

export function initialState(): DemoState {
  return { candidates: SEED.map((c) => ({ ...c })), moves: [], clock: START, sequence: 0 };
}

export function isClosed(stage: Stage): boolean {
  return (rules.allowed_transitions[stage] as readonly string[]).length === 0;
}

function refusal(rule: Rule, from: Stage, to: Stage): Refusal {
  const detail = rules.messages[rule].replace("{from}", from).replace("{to}", to);
  return { ok: false, status: 422, rule, detail };
}

// Same guard order as TransitionCandidateHandler.handle: offer-flow target, approved offer, state machine.
export function check(from: Stage, to: Stage, approvedOffer: boolean): Refusal | { ok: true } {
  if ((rules.offer_flow_stages as readonly string[]).includes(to)) return refusal("offer_flow", from, to);
  if (from === "offer_approved" && to === "hired" && !approvedOffer) return refusal("approved_offer_required", from, to);
  if (!(rules.allowed_transitions[from] as readonly string[]).includes(to)) return refusal("invalid_transition", from, to);
  return { ok: true };
}

function fakeUuid(prefix: string, n: number): string {
  return `${prefix}-7c2e-4a51-b0d3-${n.toString(16).padStart(12, "0")}`;
}

export function move(state: DemoState, id: string, to: Stage): { state: DemoState; result: Accepted | Refusal } {
  const current = state.candidates.find((c) => c.id === id);
  if (!current) throw new Error(`Unknown sample candidate ${id}`);
  const verdict = check(current.stage, to, current.approvedOffer);
  if (!verdict.ok) return { state, result: verdict };

  const sequence = state.sequence + 1;
  const clock = state.clock + 47_000;
  const time = new Date(clock).toISOString();
  const correlation = fakeUuid("9d41b6f0", sequence);
  const candidate: Candidate = { ...current, stage: to, version: current.version + 1 };
  const audit: AuditEntry = {
    action: "candidate_case.stage_transitioned",
    aggregate_type: "candidate_case",
    aggregate_id: candidate.id,
    actor_id: ACTOR_ID,
    correlation_id: correlation,
    occurred_at: time,
    metadata: { from_stage: current.stage, to_stage: to, version: candidate.version },
  };
  const envelope: Envelope = {
    specversion: "1.0",
    id: fakeUuid("e5b70c19", sequence),
    source: rules.event.source,
    type: rules.event.type,
    time,
    datacontenttype: "application/json",
    subject: candidate.id,
    tenantid: TENANT_ID,
    correlationid: correlation,
    causationid: correlation,
    data: { candidate_case_id: candidate.id, from_stage: current.stage, to_stage: to, version: candidate.version },
  };
  const entry: Move = { candidate, from: current.stage, to, previousVersion: current.version, audit, envelope };
  return {
    state: {
      candidates: state.candidates.map((c) => (c.id === id ? candidate : c)),
      moves: [entry, ...state.moves],
      clock,
      sequence,
    },
    result: { ok: true, move: entry },
  };
}
