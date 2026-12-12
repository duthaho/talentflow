import unicodedata
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, Header, HTTPException, Query, Request, Response, status
from pydantic import BeforeValidator

from app.api.candidate_presenter import present_candidate
from app.api.conditional_requests import (
    CONDITIONAL_RESPONSES,
    ETAG_RESPONSE,
    IfMatch,
    etag,
    parse_if_match,
    precondition_exception,
)
from app.api.idempotency import CommandRoute
from app.api.routing import APIRouter
from app.api.schemas import (
    CandidateCaseDetailResponse,
    CandidateCaseResponse,
    CandidateListItem,
    CandidateListResponse,
    CreateCandidateCaseRequest,
    TransitionCandidateCaseRequest,
)
from app.modules.candidates.application.create_candidate import (
    CandidateEmailAlreadyExistsError,
    CreateCandidateCommand,
    CreateCandidateHandler,
    RequisitionNotFoundError,
)
from app.modules.candidates.application.get_candidate import GetCandidateHandler
from app.modules.candidates.application.list_candidates import (
    ListCandidatesHandler,
    ListCandidatesQuery,
)
from app.modules.candidates.application.transition_candidate import (
    ApprovedOfferRequiredError,
    CandidateNotFoundError,
    ConcurrencyConflictError,
    OfferStageManagedByOfferFlowError,
    TransitionCandidateCommand,
    TransitionCandidateHandler,
)
from app.modules.candidates.domain.pii_terms import EmptyCandidateQuery, parse_candidate_query
from app.modules.candidates.infrastructure.models import CandidateCase
from app.modules.candidates.infrastructure.sqlalchemy_repository import (
    SqlAlchemyAuditRecorder,
    SqlAlchemyCandidateRepository,
    SqlAlchemyRequisitionRepository,
    SqlAlchemyUnitOfWork,
)
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.identity.security import ActorContext, permissions_for, require
from app.modules.offers.infrastructure.sqlalchemy_repository import SqlAlchemyOfferRepository
from app.modules.workflow.domain.candidate_state_machine import InvalidTransitionError
from app.shared.concurrency import (
    InvalidVersionPreconditionError,
    VersionPreconditionFailedError,
    VersionPreconditionRequiredError,
)
from app.shared.database import SessionDep
from app.shared.observability import command_conflicts


def _normalize_search_term(value: str | None) -> str | None:
    if value is None:
        return None
    if any(unicodedata.category(character) == "Cc" for character in value):
        raise ValueError("Search term must not contain control characters")
    try:
        parse_candidate_query(value)
    except EmptyCandidateQuery:
        raise ValueError("Invalid candidate query") from None
    return value.strip()


router = APIRouter(route_class=CommandRoute)


@router.get("/v1/candidate-cases", response_model=CandidateListResponse)
def list_candidate_cases(
    session: SessionDep,
    response: Response,
    actor: ActorContext = Depends(require("tenant:read")),
    stage: str | None = None,
    requisition_id: str | None = None,
    cursor: str | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    q: Annotated[
        str | None,
        Query(
            min_length=2,
            max_length=100,
            description="Exact email, or whole name words; trimmed, 2–100 characters, no controls. Email queries require candidate:pii:read.",
        ),
        BeforeValidator(_normalize_search_term),
    ] = None,
) -> CandidateListResponse:
    if q is not None and "@" in q and "candidate:pii:read" not in permissions_for(actor.role):
        raise HTTPException(403, "Email search requires candidate:pii:read")
    page = ListCandidatesHandler(SqlAlchemyCandidateRepository(session)).handle(
        ListCandidatesQuery(
            tenant_id=actor.tenant_id,
            stage=stage,
            requisition_id=requisition_id,
            cursor=cursor,
            limit=limit,
            q=q,
        )
    )
    response.headers["Cache-Control"] = "private, no-store"
    return CandidateListResponse(
        items=[CandidateListItem(**present_candidate(item.__dict__, actor)) for item in page.items],
        next_cursor=page.next_cursor,
        total=page.total,
    )


@router.get(
    "/v1/candidate-cases/{candidate_case_id}",
    response_model=CandidateCaseDetailResponse,
    responses=ETAG_RESPONSE,
)
def get_candidate_case(
    candidate_case_id: str,
    response: Response,
    session: SessionDep,
    actor: ActorContext = Depends(require("tenant:read")),
) -> CandidateCaseDetailResponse:
    try:
        detail = GetCandidateHandler(SqlAlchemyCandidateRepository(session)).handle(
            candidate_id=candidate_case_id, tenant_id=actor.tenant_id
        )
    except CandidateNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate case not found"
        ) from error
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["ETag"] = etag(detail.version)
    return CandidateCaseDetailResponse(**present_candidate(detail.__dict__, actor))


@router.post(
    "/v1/candidate-cases", response_model=CandidateCaseResponse, status_code=status.HTTP_201_CREATED
)
def create_candidate_case(
    payload: CreateCandidateCaseRequest,
    request: Request,
    response: Response,
    session: SessionDep,
    actor: ActorContext = Depends(require("candidate:create")),
    correlation_id: str | None = Header(default=None, alias="X-Correlation-Id"),
) -> CandidateCaseResponse:
    try:
        created = CreateCandidateHandler(
            candidates=SqlAlchemyCandidateRepository(session),
            requisitions=SqlAlchemyRequisitionRepository(session),
            audit=SqlAlchemyAuditRecorder(session),
            unit_of_work=SqlAlchemyUnitOfWork(session),
        ).handle(
            CreateCandidateCommand(
                tenant_id=actor.tenant_id,
                requisition_id=payload.requisition_id,
                first_name=payload.first_name,
                last_name=payload.last_name,
                email=payload.email,
                actor_id=actor.actor_id,
                correlation_id=correlation_id
                or request.headers.get("X-Request-Id")
                or str(uuid4()),
            )
        )
    except RequisitionNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Requisition not found"
        ) from error
    except CandidateEmailAlreadyExistsError as error:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(error)) from error
    response.headers["Cache-Control"] = "private, no-store"
    record = session.get(CandidateCase, created.candidate.id)
    pii = CandidatePiiVault(session).open_cases(actor.tenant_id, [record])[record.id]
    return CandidateCaseResponse(
        **present_candidate(
            dict(
                id=record.id,
                requisition_id=record.requisition_id,
                stage=record.stage,
                version=record.version,
                **pii,
            ),
            actor,
        )
    )


@router.patch(
    "/v1/candidate-cases/{candidate_case_id}/stage",
    response_model=CandidateCaseResponse,
    responses=CONDITIONAL_RESPONSES,
)
def transition_candidate_case_stage(
    candidate_case_id: str,
    payload: TransitionCandidateCaseRequest,
    request: Request,
    session: SessionDep,
    response: Response,
    if_match: IfMatch = None,
    actor: ActorContext = Depends(require("candidate:transition")),
    correlation_id: str | None = Header(default=None, alias="X-Correlation-Id"),
) -> CandidateCaseResponse:
    try:
        transitioned = TransitionCandidateHandler(
            repository=SqlAlchemyCandidateRepository(session),
            approved_offers=SqlAlchemyOfferRepository(session),
            audit=SqlAlchemyAuditRecorder(session),
            unit_of_work=SqlAlchemyUnitOfWork(session),
        ).handle(
            TransitionCandidateCommand(
                candidate_id=candidate_case_id,
                tenant_id=actor.tenant_id,
                target_stage=payload.target_stage,
                start_date=payload.start_date,
                expected_version=payload.expected_version,
                if_match=parse_if_match(
                    request.headers.getlist("if-match") if if_match is not None else None
                ),
                actor_id=actor.actor_id,
                correlation_id=correlation_id
                or request.headers.get("X-Request-Id")
                or str(uuid4()),
            )
        )
    except CandidateNotFoundError as error:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Candidate case not found"
        ) from error
    except (
        InvalidVersionPreconditionError,
        VersionPreconditionFailedError,
        VersionPreconditionRequiredError,
    ) as error:
        raise precondition_exception(error) from error
    except ConcurrencyConflictError as error:
        command_conflicts.labels("candidate_case").inc()
        session.rollback()
        current = session.get(CandidateCase, candidate_case_id)
        if current is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Candidate case not found"
            ) from error
        if current.tenant_id != actor.tenant_id:
            raise HTTPException(status_code=404, detail="Resource not found") from error
        if if_match is not None:
            raise precondition_exception(VersionPreconditionFailedError(current.version)) from error
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "detail": "Candidate case has changed; refresh and retry",
                "problem_type": "version-conflict",
                "current_version": current.version,
            },
        ) from error
    except (
        ApprovedOfferRequiredError,
        InvalidTransitionError,
        OfferStageManagedByOfferFlowError,
        ValueError,
    ) as error:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT, detail=str(error)
        ) from error
    record = session.get(CandidateCase, transitioned.id)
    assert record is not None
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["ETag"] = etag(transitioned.version)
    pii = CandidatePiiVault(session).open_cases(actor.tenant_id, [record])[record.id]
    return CandidateCaseResponse(
        **present_candidate(
            dict(
                id=record.id,
                requisition_id=record.requisition_id,
                **pii,
                hire_start_date=record.hire_start_date,
                stage=transitioned.stage.value,
                version=transitioned.version,
            ),
            actor,
        )
    )
