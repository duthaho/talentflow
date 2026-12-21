from app.modules.candidates.domain.pii_terms import EmailQuery
from app.modules.search.application.ports import (
    CandidateHydrator,
    CandidateSearchIndex,
    NameMatcher,
)
from app.modules.search.domain.query import (
    SearchFilters,
    SearchRequest,
    WordClause,
    parse_search_query,
)


class SearchCandidates:
    def __init__(
        self, index: CandidateSearchIndex, names: NameMatcher, hydrator: CandidateHydrator
    ):
        self.index, self.names, self.hydrator = index, names, hydrator

    def search(
        self, *, tenant_id, q, filters: SearchFilters, include_recommendation, cursor, limit
    ):
        words, email_ids, truncated = (), None, False
        if q is not None:
            parsed = parse_search_query(q)
            if isinstance(parsed, EmailQuery):
                email_ids = self.names.ids_for_email(tenant_id, parsed.email)
            else:
                ids, truncated = self.names.ids_for_words(tenant_id, parsed.tokens, 1000)
                words = tuple(WordClause(word, ids[word]) for word in parsed.tokens)
        hits = self.index.search(
            tenant_id=tenant_id,
            request=SearchRequest(words, email_ids, filters, include_recommendation, cursor, limit),
        )
        items = self.hydrator.hydrate(tenant_id, hits.ids)
        for item in items:
            item["matched_on"] = hits.matched_on.get(item["id"], [])
        return dict(
            items=items,
            facets=hits.facets,
            total=hits.total,
            next_cursor=hits.next_cursor,
            name_match_truncated=truncated,
        ), len(hits.ids) - len(items)
