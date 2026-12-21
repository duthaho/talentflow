import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date

from app.modules.candidates.domain.pii_terms import EmailQuery, parse_candidate_query


def parse_search_query(value: str):
    parsed = parse_candidate_query(value)
    if not isinstance(parsed, EmailQuery):
        # Count occurrences before the frozen name tokenizer deduplicates them.
        words = list(filter(None, re.split(r"[\s\-'’]+", unicodedata.normalize("NFKC", value))))
        if len(words) > 10:
            raise ValueError("Search supports at most 10 words")
    return parsed


@dataclass(frozen=True)
class WordClause:
    word: str
    name_ids: frozenset[str]


@dataclass(frozen=True)
class SearchFilters:
    stage: tuple[str, ...] = ()
    requisition_id: tuple[str, ...] = ()
    source: tuple[str, ...] = ()
    offer_status: tuple[str, ...] = ()
    recommendation: tuple[str, ...] = ()
    created_from: date | None = None
    created_to: date | None = None


@dataclass(frozen=True)
class SearchRequest:
    clauses: tuple[WordClause, ...] = ()
    email_ids: frozenset[str] | None = None
    filters: SearchFilters = field(default_factory=SearchFilters)
    include_recommendation: bool = False
    cursor: tuple[float | int | str, ...] | None = None
    limit: int = 25


@dataclass(frozen=True)
class SearchHits:
    ids: list[str]
    facets: dict[str, list[dict]]
    total: int
    next_cursor: str | None
    matched_on: dict[str, list[str]] = field(default_factory=dict)


class SearchUnavailable(Exception):
    pass
