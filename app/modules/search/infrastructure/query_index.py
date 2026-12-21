from opensearchpy.exceptions import OpenSearchException
from opentelemetry.instrumentation.utils import suppress_instrumentation

from app.modules.search.domain.cursor import encode_cursor
from app.modules.search.domain.query import SearchHits, SearchUnavailable
from app.modules.search.infrastructure.opensearch_query import build_query


class OpenSearchCandidateIndex:
    def __init__(self, client, alias="candidates"):
        self.client, self.alias = client, alias

    def search(self, *, tenant_id, request):
        try:
            # Name words also query requisition text. Never capture that body in
            # HTTP/DB instrumentation (including db.statement).
            with suppress_instrumentation():
                result = self.client.search(
                    index=self.alias, routing=tenant_id, body=build_query(tenant_id, request)
                )
            if result.get("timed_out") or result.get("_shards", {}).get("failed", 0):
                raise SearchUnavailable()
        except OpenSearchException:
            raise SearchUnavailable() from None
        hits = result["hits"]["hits"]
        page = hits[: request.limit]
        facets = {}
        for name, aggregation in result.get("aggregations", {}).items():
            facets[name] = []
            for bucket in aggregation["values"]["buckets"]:
                item = {"value": str(bucket["key"]), "count": bucket["doc_count"]}
                if name == "requisition" and bucket["label"]["buckets"]:
                    item["label"] = bucket["label"]["buckets"][0]["key"]
                facets[name].append(item)
        return SearchHits(
            ids=[hit["_id"] for hit in page],
            total=result["hits"]["total"]["value"],
            facets=facets,
            next_cursor=encode_cursor(page[-1]["sort"]) if len(hits) > request.limit else None,
            matched_on={
                hit["_id"]: sorted({name.split(":")[0] for name in hit.get("matched_queries", [])})
                for hit in page
            },
        )
