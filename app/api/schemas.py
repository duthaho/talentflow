from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.candidates.domain.start_date import validate_start_date


class CreateTenantRequest(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(pattern=r"^[a-z0-9-]{2,80}$")
    admin_id: str = Field(min_length=1, max_length=128)


class TenantResponse(BaseModel):
    id: str
    name: str
    slug: str


class WebhooksFeature(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    delivery_paused: bool


class Features(BaseModel):
    model_config = ConfigDict(extra="forbid")
    onboarding: bool = False
    search: bool = False
    webhooks: WebhooksFeature


class CurrentActorResponse(BaseModel):
    user_id: str
    email: str | None
    display_name: None = None
    tenant_id: str
    tenant_name: str
    role: Literal["tenant_admin", "recruiter", "auditor", "hiring_manager", "interviewer"]
    permissions: list[str]
    features: Features


class CreateRequisitionRequest(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    department: str = Field(min_length=2, max_length=120)


class SetRequisitionPublicationRequest(BaseModel):
    published: bool = Field(strict=True)


class RequisitionResponse(BaseModel):
    id: str
    title: str
    department: str
    published: bool = False
    published_at: datetime | None = None


class RequisitionListResponse(BaseModel):
    tenant_slug: str
    items: list[RequisitionResponse]
    next_cursor: str | None
    total: int


class CreateCandidateCaseRequest(BaseModel):
    requisition_id: str = Field(min_length=36, max_length=36)
    first_name: str = Field(min_length=1, max_length=100)
    last_name: str = Field(min_length=1, max_length=100)
    email: str = Field(min_length=3, max_length=320)


class TransitionCandidateCaseRequest(BaseModel):
    start_date: date | None = None

    target_stage: str = Field(min_length=3, max_length=40)
    expected_version: int | None = Field(
        default=None, ge=1, description="Legacy version precondition; alternatively supply If-Match"
    )

    @model_validator(mode="after")
    def valid_start_date(self):
        validate_start_date(self.target_stage, self.start_date, datetime.now(UTC).date())
        return self


class CandidateCaseResponse(BaseModel):
    hire_start_date: date | None = None
    id: str
    requisition_id: str
    first_name: str
    last_name: str
    email: str = Field(description="Masked as x***@domain without candidate:pii:read")
    stage: str
    version: int


class CandidateConsentResponse(BaseModel):
    version: str
    text: str | None
    accepted_at: datetime


class CandidateCaseDetailResponse(CandidateCaseResponse):
    created_at: datetime
    source: Literal["staff", "careers"] = "staff"
    consent: CandidateConsentResponse | None = None


class CandidateListItem(BaseModel):
    id: str
    requisition_id: str
    first_name: str
    last_name: str
    email: str = Field(description="Masked as x***@domain without candidate:pii:read")
    stage: str
    version: int


class CandidateListResponse(BaseModel):
    items: list[CandidateListItem]
    next_cursor: str | None
    total: int


class CreateInterviewRequest(BaseModel):
    interviewer_id: str = Field(min_length=1, max_length=128)
    scheduled_at: datetime


class InterviewResponse(BaseModel):
    id: str
    candidate_case_id: str
    interviewer_id: str
    scheduled_at: datetime


class InterviewListItem(BaseModel):
    id: str
    candidate_case_id: str
    candidate_name: str
    requisition_title: str
    interviewer_id: str
    interviewer_email: str | None
    scheduled_at: datetime
    feedback_submitted: bool


class InterviewListResponse(BaseModel):
    items: list[InterviewListItem]
    next_cursor: str | None
    total: int


class InterviewerItem(BaseModel):
    id: str
    email: str | None


class InterviewerListResponse(BaseModel):
    items: list[InterviewerItem]


class SubmitFeedbackRequest(BaseModel):
    score: int = Field(ge=1, le=5)
    recommendation: str = Field(pattern=r"^(strong_hire|hire|no_hire|strong_no_hire)$")
    comments: str = Field(min_length=1, max_length=5000)


class FeedbackResponse(BaseModel):
    id: str
    interview_id: str
    score: int
    recommendation: str
    comments: str


class CreateOfferRequest(BaseModel):
    title: str = Field(min_length=2, max_length=160)
    annual_salary: int = Field(gt=0)
    currency: str = Field(pattern=r"^[A-Z]{3}$")


class ApproveOfferRequest(BaseModel):
    decision: str = Field(pattern=r"^(approved|rejected)$")
    expected_version: int | None = Field(
        default=None, ge=1, description="Legacy version precondition; alternatively supply If-Match"
    )
    reason: str | None = None

    @model_validator(mode="after")
    def validate_reason(self) -> ApproveOfferRequest:
        if self.reason is not None:
            self.reason = self.reason.strip() or None
        if self.reason is not None and len(self.reason) > 500:
            raise ValueError("Reason must be at most 500 characters")
        if self.decision == "rejected" and self.reason is None:
            raise ValueError("A rejection requires a reason")
        return self


class OfferResponse(BaseModel):
    id: str
    status: str
    approval_step: int
    version: int
    candidate_stage: str


class OfferSummaryResponse(BaseModel):
    id: str
    candidate_case_id: str
    title: str
    annual_salary: int
    currency: str
    status: str
    approval_step: int
    awaiting_role: str | None
    version: int
    can_decide: bool


class OfferPageResponse(BaseModel):
    items: list[OfferSummaryResponse]
    next_cursor: str | None
    total: int


class OfferDecisionResponse(BaseModel):
    step: int
    decision: str
    actor_id: str
    decided_at: datetime | None
    reason: str | None


class OfferDetailResponse(OfferSummaryResponse):
    decisions: list[OfferDecisionResponse]


class CreateCalendarSubscriptionRequest(BaseModel):
    interviewer_id: str | None = Field(default=None, min_length=1, max_length=128)


class CalendarSubscriptionResponse(BaseModel):
    id: str
    interviewer_id: str
    feed_url: str
    expires_at: datetime


class CalendarSubscriptionSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    created_at: datetime
    expires_at: datetime


class RetentionPolicyRequest(BaseModel):
    retention_days: int = Field(ge=1, le=3650)


class RetentionPolicyResponse(BaseModel):
    retention_days: int


class RetentionPolicyReadResponse(BaseModel):
    retention_days: int | None


class LegalHoldResponse(BaseModel):
    held: bool
    reason: str | None
    placed_at: datetime | None
    placed_by: str | None


class AttachmentPolicyResponse(BaseModel):
    max_bytes: int
    allowed_content_types: list[str]


class LegalHoldRequest(BaseModel):
    held: bool
    reason: str | None = Field(default=None, min_length=1, max_length=500)


class RetentionPurgeResponse(BaseModel):
    purged_count: int


class AttachmentResponse(BaseModel):
    id: str
    document_type: str
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    created_at: datetime


class PipelineCandidateSummary(BaseModel):
    total: int
    by_stage: dict[str, int]


class PipelineOfferSummary(BaseModel):
    total: int
    by_status: dict[str, int]


class PipelineInterviewSummary(BaseModel):
    scheduled_total: int
    feedback_submitted_total: int


class PipelineReportResponse(BaseModel):
    candidates: PipelineCandidateSummary
    offers: PipelineOfferSummary
    interviews: PipelineInterviewSummary


class AuditEventResponse(BaseModel):
    id: str
    action: str
    aggregate_type: str
    aggregate_id: str
    correlation_id: str


class CaseAuditEventItem(BaseModel):
    id: str
    action: str
    aggregate_type: str
    aggregate_id: str
    actor_id: str
    occurred_at: datetime
    metadata: dict[str, object]


class CaseAuditEventPage(BaseModel):
    items: list[CaseAuditEventItem]
    next_cursor: str | None
