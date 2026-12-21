from datetime import UTC, datetime

from app.modules.search.application.ports import CandidateIndexWriter, CandidateStateReader

EVENTS = (
    "candidate_case.created.v1",
    "candidate_case.stage_changed.v1",
    "candidate_case.erased.v1",
    "interview.scheduled.v1",
    "interview.feedback_submitted.v1",
    "offer.created.v1",
    "offer.approval_recorded.v1",
)


class ProjectCandidate:
    def __init__(self, reader: CandidateStateReader, index: CandidateIndexWriter):
        self.reader, self.index = reader, index

    def apply(self, event: dict) -> str:
        if event["type"] not in EVENTS:
            return "ignored"
        tenant_id = event["tenantid"]
        with self.reader.snapshot(tenant_id) as state:
            case_id = event["data"].get("candidate_case_id")
            if case_id is None and event["type"].startswith("offer."):
                case_id = state.case_for_offer(event["data"]["offer_id"])
            if case_id is None:
                return "skipped"
            document = (
                None
                if event["type"] == "candidate_case.erased.v1"
                else state.document(case_id, datetime.now(UTC))
            )
        # Resolve AFTER the read: a newly registered rebuild member receives this state.
        targets = self.index.members("candidates-sync")
        if not targets:
            raise RuntimeError("search_not_bootstrapped")
        for target in targets:
            if document is None:
                self.index.delete(target, tenant_id, case_id)
            else:
                self.index.write(target, document)
        return "deleted" if document is None else "projected"
