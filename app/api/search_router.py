from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, BeforeValidator
from sqlalchemy import select

from app.api.candidate_presenter import present_candidate
from app.api.candidate_router import _normalize_search_term
from app.api.routing import APIRouter
from app.modules.candidates.infrastructure.name_lookup import CandidateNameLookup
from app.modules.candidates.infrastructure.sqlalchemy_repository import (
    SqlAlchemyCandidateRepository,
)
from app.modules.feature_flags.application.flags import SEARCH_CANDIDATES, Context
from app.modules.identity.security import ActorContext, permissions_for, require
from app.modules.offers.persistence import Offer
from app.modules.search.application.search_candidates import SearchCandidates
from app.modules.search.domain.cursor import decode_cursor
from app.modules.search.domain.query import SearchFilters, SearchUnavailable, parse_search_query
from app.modules.search.infrastructure.metrics import stale_hits
from app.modules.search.infrastructure.opensearch import build_client
from app.modules.search.infrastructure.query_index import OpenSearchCandidateIndex
from app.modules.search.infrastructure.settings import SearchSettings
from app.modules.workflow.domain.candidate_state_machine import CandidateStage
from app.shared.database import SessionDep

router = APIRouter()


class SearchRequisition(BaseModel):
    id: str
    title: str
    department: str


class SearchItem(BaseModel):
    id: str
    first_name: str
    last_name: str
    email: str
    stage: str
    source: str
    requisition: SearchRequisition
    offer_status: str | None
    created_at: datetime
    matched_on: list[str]


class FacetBucket(BaseModel):
    value: str
    count: int
    label: str | None = None


class CandidateSearchResponse(BaseModel):
    items: list[SearchItem]
    facets: dict[str, list[FacetBucket]]
    next_cursor: str | None
    total: int
    name_match_truncated: bool


def search_actor(request: Request, actor: ActorContext = Depends(require("tenant:read"))):
    if not request.app.state.feature_flags.is_enabled(
        SEARCH_CANDIDATES, Context(actor.tenant_id, actor.role)
    ):
        raise HTTPException(404, "Resource not found")
    settings = request.app.state.runtime_settings
    if settings.rate_limit_enabled:
        try:
            decision = request.app.state.rate_limiter.consume(
                f"talentflow:rate-limit:candidate-search:{actor.tenant_id}:{actor.actor_id}",
                limit=settings.rate_limit_requests_per_minute,
                window_seconds=60,
            )
        except Exception:
            raise HTTPException(
                503,
                {"problem_type": "search-unavailable", "detail": "Search temporarily unavailable"},
            ) from None
        if not decision.allowed:
            raise HTTPException(
                429, "Rate limit exceeded", headers={"Retry-After": str(decision.retry_after)}
            )
    return actor


def search_index(request: Request, actor: ActorContext = Depends(search_actor)):
    client = build_client(SearchSettings(app_env=request.app.state.runtime_settings.app_env))
    try:
        yield OpenSearchCandidateIndex(client)
    finally:
        client.close()


class CandidateSearchHydrator:
    def __init__(self, session, actor):
        self.session, self.actor = session, actor

    def hydrate(self, tenant_id, ids):
        items = SqlAlchemyCandidateRepository(self.session).get_many(tenant_id, ids)
        offers = dict(
            self.session.execute(
                select(Offer.candidate_case_id, Offer.status).where(
                    Offer.tenant_id == tenant_id,
                    Offer.candidate_case_id.in_([item["id"] for item in items]),
                )
            ).all()
        )
        for item in items:
            item["offer_status"] = offers.get(item["id"])
        return present_candidate(items, self.actor)


def normalize_query(value):
    value = _normalize_search_term(value)
    if value is not None:
        parse_search_query(value)
    return value


@router.get(
    "/v1/candidate-search",
    response_model=CandidateSearchResponse,
    responses={
        403: {"description": "Permission denied"},
        404: {"description": "Feature disabled"},
        503: {"description": "Search or key service unavailable"},
    },
)
def search_candidates(
    request: Request,
    response: Response,
    session: SessionDep,
    actor: ActorContext = Depends(search_actor),
    index=Depends(search_index),
    q: Annotated[
        str | None, Query(min_length=2, max_length=100), BeforeValidator(normalize_query)
    ] = None,
    stage: Annotated[list[CandidateStage] | None, Query(max_length=20)] = None,
    requisition_id: Annotated[
        list[Annotated[str, Query(min_length=1, max_length=36)]] | None, Query(max_length=100)
    ] = None,
    source: Annotated[list[Literal["staff", "careers"]] | None, Query(max_length=2)] = None,
    offer_status: Annotated[
        list[Literal["none", "pending_approval", "approved", "rejected"]] | None,
        Query(max_length=4),
    ] = None,
    recommendation: Annotated[
        list[Literal["strong_hire", "hire", "no_hire", "strong_no_hire"]] | None,
        Query(max_length=4),
    ] = None,
    created_from: date | None = None,
    created_to: date | None = None,
    cursor: Annotated[str | None, Query(max_length=1024)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    permissions = permissions_for(actor.role)
    if q is not None and "@" in q and "candidate:pii:read" not in permissions:
        raise HTTPException(403, "Email search requires candidate:pii:read")
    if recommendation and "interview:manage" not in permissions:
        raise HTTPException(403, "Recommendation search requires interview:manage")
    if (created_from and created_to and created_from > created_to) or created_to == date.max:
        raise HTTPException(422, "Invalid created date range")
    try:
        after = decode_cursor(cursor)
    except ValueError:
        raise HTTPException(422, "Invalid search cursor") from None
    filters = SearchFilters(
        tuple(stage or ()),
        tuple(requisition_id or ()),
        tuple(source or ()),
        tuple(offer_status or ()),
        tuple(recommendation or ()),
        created_from,
        created_to,
    )
    try:
        result, discarded = SearchCandidates(
            index, CandidateNameLookup(session), CandidateSearchHydrator(session, actor)
        ).search(
            tenant_id=actor.tenant_id,
            q=q,
            filters=filters,
            include_recommendation="interview:manage" in permissions,
            cursor=after,
            limit=limit,
        )
    except SearchUnavailable:
        raise HTTPException(
            503, {"problem_type": "search-unavailable", "detail": "Search temporarily unavailable"}
        ) from None
    stale_hits.inc(discarded)
    response.headers["Cache-Control"] = "private, no-store"
    return result
