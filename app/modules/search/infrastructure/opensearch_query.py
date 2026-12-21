"""The single DSL builder. Aggregations always inherit the authenticated tenant query."""

from datetime import timedelta

from app.modules.search.domain.query import SearchRequest

FACETS = {
    "stage": "stage",
    "requisition": "requisition_id",
    "source": "source",
    "offer_status": "offer_status",
    "recommendation": "latest_recommendation",
}


def build_query(tenant_id: str, request: SearchRequest) -> dict:
    selected = {}
    for name, field in FACETS.items():
        if name == "recommendation" and not request.include_recommendation:
            continue
        values = getattr(request.filters, "requisition_id" if name == "requisition" else name)
        if values:
            selected[name] = {"terms": {field: list(values)}}
    base = [{"term": {"tenant_id": tenant_id}}]
    dates = {}
    if request.filters.created_from:
        dates["gte"] = request.filters.created_from.isoformat()
    if request.filters.created_to:
        dates["lt"] = (request.filters.created_to + timedelta(days=1)).isoformat()
    if dates:
        base.append({"range": {"created_at": dates}})
    must = []
    if request.email_ids is not None:
        must.append({"ids": {"values": sorted(request.email_ids), "_name": "email"}})
    else:
        for position, clause in enumerate(request.clauses):
            text = {
                "bool": {
                    "should": [
                        {
                            "match": {
                                field: {
                                    "query": clause.word,
                                    "fuzziness": "AUTO",
                                    "prefix_length": 1,
                                    "max_expansions": 25,
                                }
                            }
                        }
                        for field in ("requisition_title", "requisition_department", "skills")
                    ],
                    "minimum_should_match": 1,
                    "_name": f"requisition:{position}",
                }
            }
            choices = [text]
            if clause.name_ids:
                choices.append(
                    {
                        "ids": {
                            "values": sorted(clause.name_ids),
                            "boost": 3,
                            "_name": f"name:{position}",
                        }
                    }
                )
            must.append({"bool": {"should": choices, "minimum_should_match": 1}})
    aggregations = {}
    for name, field in FACETS.items():
        if name == "recommendation" and not request.include_recommendation:
            continue
        buckets = {"terms": {"field": field, "size": 1000}}
        if name == "requisition":
            buckets["aggs"] = {"label": {"terms": {"field": "requisition_title.raw", "size": 1}}}
        aggregations[name] = {
            "filter": {
                "bool": {"filter": [value for key, value in selected.items() if key != name]}
            },
            "aggs": {"values": buckets},
        }
    body = {
        "_source": False,
        "track_total_hits": True,
        "size": request.limit + 1,
        "query": {"bool": {"filter": base, "must": must}},
        "post_filter": {"bool": {"filter": list(selected.values())}},
        "aggs": aggregations,
        "sort": ([{"_score": "desc"}] if must else [{"created_at": "desc"}])
        + [{"candidate_case_id": "asc"}],
    }
    if request.cursor is not None:
        body["search_after"] = list(request.cursor)
    return body
