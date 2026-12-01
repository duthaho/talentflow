import type { Messages } from "@/messages";
import { REPO_URL } from "@/site";

export type PatternId = keyof Messages["inside"]["patterns"];

// AC9: every link points at this commit, which must be an ancestor of main (scripts/check-links.mjs).
export const PINNED_COMMIT = "abe09598ce3ec930114baf6cef46722cfe2c5657";

export type Pattern = {
  id: PatternId;
  code: string;
  tests: string;
  adr?: { number: string; path: string };
};

export const PATTERNS: readonly Pattern[] = [
  {
    id: "state-machine",
    code: "app/modules/workflow/domain/candidate_state_machine.py",
    tests: "tests/unit/modules/workflow/test_candidate_transitions.py",
    adr: { number: "001", path: "docs/adr/001-modular-monolith-clean-architecture.md" },
  },
  {
    id: "optimistic-locking",
    code: "app/modules/candidates/infrastructure/sqlalchemy_repository.py",
    tests: "tests/integration/test_candidate_stage_transition.py",
    adr: { number: "007", path: "docs/adr/007-conditional-requests.md" },
  },
  {
    id: "audit",
    code: "app/modules/audit/application/case_timeline.py",
    tests: "tests/integration/test_candidate_case_timeline.py",
  },
  {
    id: "outbox",
    code: "app/modules/notifications/application/outbox_publisher.py",
    tests: "tests/integration/test_approval_outbox.py",
    adr: { number: "002", path: "docs/adr/002-transactional-outbox.md" },
  },
  {
    id: "worker",
    code: "app/modules/notifications/application/delivery_worker.py",
    tests: "tests/unit/modules/notifications/test_delivery_worker.py",
    adr: { number: "002", path: "docs/adr/002-transactional-outbox.md" },
  },
  {
    id: "event-contract",
    code: "docs/events/asyncapi.yaml",
    tests: "tests/unit/test_event_catalog.py",
    adr: { number: "006", path: "docs/adr/006-integration-event-contract.md" },
  },
  {
    id: "rbac",
    code: "app/modules/identity/security.py",
    tests: "tests/integration/test_tenant_rbac.py",
  },
  {
    id: "approval-policy",
    code: "app/modules/offers/domain/approval_policy.py",
    tests: "tests/unit/modules/offers/test_approval_policy.py",
  },
];

export function blobUrl(path: string): string {
  return `${REPO_URL}/blob/${PINNED_COMMIT}/${path}`;
}
