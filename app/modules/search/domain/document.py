from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class CandidateSearchDocument:
    tenant_id: str
    candidate_case_id: str
    requisition_id: str
    requisition_title: str
    requisition_department: str
    stage: str
    source: str
    offer_status: str
    latest_recommendation: str | None
    created_at: datetime
    terminal_at: datetime | None
    projected_at: datetime
    skills: tuple[str, ...] = ()

    def source_fields(self) -> dict:
        # Explicit allowlist. Never serialize an ORM object or its __dict__.
        return {
            "tenant_id": self.tenant_id,
            "candidate_case_id": self.candidate_case_id,
            "requisition_id": self.requisition_id,
            "requisition_title": self.requisition_title,
            "requisition_department": self.requisition_department,
            "stage": self.stage,
            "source": self.source,
            "offer_status": self.offer_status,
            "latest_recommendation": self.latest_recommendation,
            "skills": list(self.skills),
            "created_at": self.created_at.isoformat(),
            "terminal_at": self.terminal_at.isoformat() if self.terminal_at else None,
            "projected_at": self.projected_at.isoformat(),
        }
