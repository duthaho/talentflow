import logging
from datetime import UTC, datetime
from uuid import uuid4

from opensearchpy import NotFoundError, OpenSearch
from opensearchpy.helpers import scan

from app.modules.search.domain.document import CandidateSearchDocument

READ_ALIAS = "candidates"
SYNC_ALIAS = "candidates-sync"


def mapping():
    text = {"type": "text", "analyzer": "folding", "fields": {"raw": {"type": "keyword"}}}
    return {
        "dynamic": "strict",
        "properties": {
            **{
                key: {"type": "keyword"}
                for key in (
                    "tenant_id",
                    "candidate_case_id",
                    "requisition_id",
                    "stage",
                    "source",
                    "offer_status",
                    "latest_recommendation",
                )
            },
            "requisition_title": text,
            "requisition_department": text,
            "skills": text,
            **{key: {"type": "date"} for key in ("created_at", "terminal_at", "projected_at")},
        },
    }


def build_client(settings):
    for name in ("opensearch", "opensearchpy", "opensearchpy.trace", "urllib3"):
        logging.getLogger(name).setLevel(logging.WARNING)
    return OpenSearch(
        hosts=[settings.opensearch_url],
        http_auth=(settings.opensearch_username, settings.opensearch_password.get_secret_value())
        if settings.opensearch_username
        else None,
        verify_certs=settings.opensearch_verify_certs,
        timeout=5,
        max_retries=0,
    )


class OpenSearchIndex:
    def __init__(self, client):
        self.client = client

    def members(self, alias):
        try:
            return sorted(self.client.indices.get_alias(name=alias))
        except NotFoundError:
            return []

    def create(self):
        index = f"candidates-v{datetime.now(UTC):%Y%m%d%H%M%S%f}-{uuid4().hex[:8]}"
        self.client.indices.create(
            index=index,
            body={
                "settings": {
                    "number_of_shards": 1,
                    "number_of_replicas": 0,
                    "refresh_interval": "-1",
                    "analysis": {
                        "analyzer": {
                            "folding": {
                                "tokenizer": "standard",
                                "filter": ["lowercase", "asciifolding"],
                            }
                        }
                    },
                },
                "mappings": mapping(),
            },
        )
        return index

    def add_sync(self, index):
        self.client.indices.put_alias(index=index, name=SYNC_ALIAS)

    def write(self, index, document: CandidateSearchDocument, *, create=False):
        # A retained index may have an older mapping; never send it newer fields.
        allowed = self.client.indices.get_mapping(index=index)[index]["mappings"]["properties"]
        fields = {key: value for key, value in document.source_fields().items() if key in allowed}
        if create:
            result = self.client.bulk(
                body=[
                    {
                        "create": {
                            "_index": index,
                            "_id": document.candidate_case_id,
                            "routing": document.tenant_id,
                        }
                    },
                    fields,
                ]
            )
            item = result["items"][0]["create"]
            if item["status"] not in (201, 409):
                raise RuntimeError("search_bulk_failed")
        else:
            self.client.index(
                index=index, id=document.candidate_case_id, routing=document.tenant_id, body=fields
            )

    def delete(self, index, tenant_id, case_id):
        # An event may name another tenant's ID. Never issue an unguarded delete.
        self.refresh(index)
        response = self.client.delete_by_query(
            index=index,
            routing=tenant_id,
            conflicts="proceed",
            refresh=True,
            body={
                "query": {
                    "bool": {
                        "filter": [
                            {"ids": {"values": [case_id]}},
                            {"term": {"tenant_id": tenant_id}},
                        ]
                    }
                }
            },
        )
        if (
            response.get("failures")
            or response.get("version_conflicts")
            or response.get("timed_out")
        ):
            raise RuntimeError("search_delete_incomplete")

    def ids(self, index, tenant_id):
        return [
            hit["_id"]
            for hit in scan(
                self.client,
                index=index,
                routing=tenant_id,
                query={"_source": False, "query": {"term": {"tenant_id": tenant_id}}},
            )
        ]

    def refresh(self, index):
        self.client.indices.refresh(index=index)

    def swap(self, index):
        live = self.members(READ_ALIAS)
        sync = self.members(SYNC_ALIAS)
        actions = [{"remove": {"index": member, "alias": READ_ALIAS}} for member in live]
        actions.append({"add": {"index": index, "alias": READ_ALIAS}})
        for member in self.members("candidates-previous"):
            actions.append({"remove": {"index": member, "alias": "candidates-previous"}})
        for member in live:
            if member != index:
                actions.append({"add": {"index": member, "alias": "candidates-previous"}})
        for member in sync:
            if member not in {*live, index}:
                actions.append({"remove": {"index": member, "alias": SYNC_ALIAS}})
        self.client.indices.put_settings(index=index, body={"index": {"refresh_interval": "1s"}})
        self.client.indices.update_aliases(body={"actions": actions})
        self.cleanup()

    def cleanup(self):
        # Preserve the recorded previous index even after a crash. Only the rebuild
        # lock holder calls this, so no other rebuild's new index can be removed.
        live = set(self.members(READ_ALIAS))
        try:
            indices = self.client.indices.get(index="candidates-v*", allow_no_indices=True)
        except NotFoundError:
            indices = {}
        for index, info in indices.items():
            previous = info.get("aliases", {}).get("candidates-previous") is not None
            if index not in live and not previous:
                self.client.indices.delete(index=index)
