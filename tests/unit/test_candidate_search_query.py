import json
from datetime import date
from itertools import product

import pytest

from app.modules.search.domain.cursor import decode_cursor, encode_cursor
from app.modules.search.domain.query import SearchFilters, SearchRequest, WordClause
from app.modules.search.infrastructure.opensearch_query import build_query


@pytest.mark.parametrize("selected", list(product((False, True), repeat=5)))
def test_tenant_scope_in_query_and_every_self_excluding_facet(selected):
    values = ("screening", "req-b", "careers", "approved", "hire")
    filters = SearchFilters(
        *(tuple([v]) if enabled else () for v, enabled in zip(values, selected, strict=True))
    )
    body = build_query("tenant-a", SearchRequest(filters=filters, include_recommendation=True))
    assert {"term": {"tenant_id": "tenant-a"}} in body["query"]["bool"]["filter"]
    assert "tenant_id" not in json.dumps(body["post_filter"])
    for name, field in (
        ("stage", "stage"),
        ("requisition", "requisition_id"),
        ("source", "source"),
        ("offer_status", "offer_status"),
        ("recommendation", "latest_recommendation"),
    ):
        scoped = body["aggs"][name]["filter"]["bool"]["filter"]
        assert all(field not in condition["terms"] for condition in scoped)
        assert len(scoped) == sum(selected) - bool(
            getattr(filters, "requisition_id" if name == "requisition" else name)
        )


def test_per_word_boolean_fuzzy_limits_source_disabled_and_permission_omission():
    body = build_query(
        "a",
        SearchRequest(
            clauses=(
                WordClause("nguyen", frozenset({"ha", "lan"})),
                WordClause("backend", frozenset()),
            )
        ),
    )
    assert body["_source"] is False
    assert len(body["query"]["bool"]["must"]) == 2
    encoded = json.dumps(body)
    assert "latest_recommendation" not in encoded
    assert "query_string" not in encoded
    assert '"prefix_length": 1' in encoded
    assert '"max_expansions": 25' in encoded
    assert '"fuzziness": "AUTO"' in encoded
    assert body["query"]["bool"]["must"][0]["bool"]["minimum_should_match"] == 1


def test_email_sends_only_ids_and_date_range_is_inclusive():
    body = build_query(
        "a",
        SearchRequest(
            email_ids=frozenset({"ha"}),
            filters=SearchFilters(created_from=date(2026, 1, 1), created_to=date(2026, 1, 2)),
        ),
    )
    assert body["query"]["bool"]["must"] == [{"ids": {"values": ["ha"], "_name": "email"}}]
    assert "match" not in json.dumps(body)
    assert body["query"]["bool"]["filter"][1] == {
        "range": {"created_at": {"gte": "2026-01-01", "lt": "2026-01-03"}}
    }


def test_cursor_only_carries_sort_and_current_scope_wins():
    cursor = encode_cursor([1.2, "ha"])
    assert json.loads(__import__("base64").urlsafe_b64decode(cursor)) == [1.2, "ha"]
    body = build_query(
        "new-tenant",
        SearchRequest(cursor=decode_cursor(cursor), filters=SearchFilters(stage=("applied",))),
    )
    assert body["search_after"] == [1.2, "ha"]
    assert body["query"]["bool"]["filter"] == [{"term": {"tenant_id": "new-tenant"}}]
    assert body["post_filter"] == {"bool": {"filter": [{"terms": {"stage": ["applied"]}}]}}


@pytest.mark.parametrize(
    "value",
    [
        "bad",
        "!",
        "x" * 1025,
        *[
            encode_cursor(v)
            for v in (
                {"tenant_id": "b"},
                [],
                [1, "ha", "b"],
                [True, "ha"],
                [float("nan"), "ha"],
                ["query", "ha"],
                [1, "x" * 37],
            )
        ],
    ],
)
def test_cursor_tampering_rejected(value):
    with pytest.raises(ValueError, match="Invalid search cursor"):
        decode_cursor(value)


@pytest.mark.parametrize("result", [{"timed_out": True}, {"_shards": {"failed": 1}}])
def test_incomplete_search_fails_closed(result):
    from types import SimpleNamespace

    from app.modules.search.domain.query import SearchUnavailable
    from app.modules.search.infrastructure.query_index import OpenSearchCandidateIndex

    with pytest.raises(SearchUnavailable):
        OpenSearchCandidateIndex(SimpleNamespace(search=lambda **kwargs: result)).search(
            tenant_id="a", request=SearchRequest()
        )
