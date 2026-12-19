import json
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import pytest
from prometheus_client import REGISTRY

from app.modules.notifications.application.event_consumer import PoisonMessage
from app.modules.search.application.project import ProjectCandidate
from app.modules.search.application.rebuild import RebuildCandidates
from app.modules.search.domain.document import CandidateSearchDocument
from app.modules.search.infrastructure.consumer import SearchConsumer, decode_event
from app.modules.search.infrastructure.opensearch import OpenSearchIndex, build_client, mapping
from app.modules.search.infrastructure.settings import SearchSettings


def envelope(kind="candidate_case.created.v1", **data):
    case_id = str(uuid4())
    return dict(
        id=str(uuid4()),
        tenantid=str(uuid4()),
        subject=case_id,
        type=kind,
        source="urn:talentflow:candidates",
        specversion="1.0",
        datacontenttype="application/json",
        time=datetime.now(UTC).isoformat(),
        data={"candidate_case_id": case_id, **data},
    )


def document():
    return CandidateSearchDocument(
        "tenant",
        "case",
        "req",
        "Backend",
        "Engineering",
        "applied",
        "staff",
        "none",
        None,
        datetime.now(UTC),
        None,
        datetime.now(UTC),
    )


class Reader:
    def __init__(self, doc):
        self.doc = doc

    def tenant_ids(self):
        return ["tenant"]

    @contextmanager
    def snapshot(self, tenant):
        yield SimpleNamespace(
            document=lambda *_: self.doc, case_ids=lambda: ["case"], case_for_offer=lambda _: "case"
        )


def test_mapping_and_document_exact_allowlist():
    expected = {
        "tenant_id",
        "candidate_case_id",
        "requisition_id",
        "requisition_title",
        "requisition_department",
        "stage",
        "source",
        "offer_status",
        "latest_recommendation",
        "skills",
        "created_at",
        "terminal_at",
        "projected_at",
    }
    assert set(mapping()["properties"]) == set(document().source_fields()) == expected
    assert mapping()["dynamic"] == "strict"
    assert document().source_fields()["skills"] == []


def test_projection_rereads_and_resolves_write_set_after_snapshot():
    calls = []
    reader = Reader(document())
    original = reader.snapshot

    @contextmanager
    def snapshot(tenant):
        calls.append("read")
        with original(tenant) as state:
            yield state
        calls.append("read_done")

    reader.snapshot = snapshot
    index = Mock()
    index.members.side_effect = lambda _: calls.append("resolve") or ["old", "new"]
    assert ProjectCandidate(reader, index).apply(envelope()) == "projected"
    assert calls == ["read", "read_done", "resolve"]
    assert index.write.call_count == 2
    assert index.write.call_args.args[1].tenant_id == "tenant"


@pytest.mark.parametrize("erased,missing", [(True, False), (False, True)])
def test_missing_or_erased_deletes_all_sync_members(erased, missing):
    event = envelope("candidate_case.erased.v1" if erased else "candidate_case.created.v1")
    index = Mock()
    index.members.return_value = ["live", "previous", "building"]
    result = ProjectCandidate(Reader(None if missing else document()), index).apply(event)
    assert result == "deleted"
    assert index.delete.call_count == 3
    assert index.delete.call_args.args[1:] == (
        event["tenantid"],
        event["data"]["candidate_case_id"],
    )
    index.write.assert_not_called()


def test_unknown_ignored_and_offer_fallback():
    index = Mock()
    index.members.return_value = ["live"]
    projector = ProjectCandidate(Reader(document()), index)
    assert projector.apply(envelope("candidate_case.future.v1")) == "ignored"
    event = envelope("offer.approval_recorded.v1", offer_id=str(uuid4()))
    del event["data"]["candidate_case_id"]
    assert projector.apply(event) == "projected"
    index.members.return_value = []
    with pytest.raises(RuntimeError, match="not_bootstrapped"):
        projector.apply(envelope())


def test_rebuild_creates_and_reconciles_before_swap():
    index = Mock()
    index.create.return_value = "new"
    index.ids.return_value = ["case", "erased"]
    assert RebuildCandidates(Reader(document()), index).run() == "new"
    assert index.write.call_count == 1
    assert index.write.call_args.kwargs == {"create": True}
    index.delete.assert_called_once_with("new", "tenant", "erased")
    names = [call[0] for call in index.mock_calls]
    assert (
        names.index("add_sync") < names.index("write") < names.index("delete") < names.index("swap")
    )


@pytest.mark.parametrize(
    "field,value",
    [
        ("time", "bad"),
        ("tenantid", "bad"),
        ("specversion", "2"),
        ("data", []),
        ("source", "urn:evil"),
    ],
)
def test_invalid_event_is_poison(field, value):
    event = envelope()
    event[field] = value
    with pytest.raises(PoisonMessage):
        decode_event(json.dumps(event).encode())


def test_unknown_bound_type_is_tolerated():
    event = envelope("candidate_case.future.v1")
    assert decode_event(json.dumps(event).encode()) == event


def test_histogram_uses_completion_clock():
    now = datetime.now(UTC)
    event = envelope()
    event["time"] = (now - timedelta(seconds=2)).isoformat()
    projector = Mock()
    projector.apply.return_value = "projected"
    before = REGISTRY.get_sample_value("talentflow_search_projection_lag_seconds_sum")
    SearchConsumer(None, projector, clock=lambda: now).apply(event)
    assert REGISTRY.get_sample_value("talentflow_search_projection_lag_seconds_sum") - before == 2


def test_delete_is_refreshed_routed_and_tenant_guarded():
    client = Mock()
    client.delete_by_query.return_value = {}
    OpenSearchIndex(client).delete("live", "tenant", "case")
    client.indices.refresh.assert_called_once_with(index="live")
    query = client.delete_by_query.call_args.kwargs
    assert query["routing"] == "tenant"
    assert {"term": {"tenant_id": "tenant"}} in query["body"]["query"]["bool"]["filter"]
    client.delete_by_query.return_value = {"version_conflicts": 1}
    with pytest.raises(RuntimeError, match="delete_incomplete"):
        OpenSearchIndex(client).delete("live", "tenant", "case")


def test_bulk_only_ignores_conflicts():
    client = Mock()
    client.indices.get_mapping.return_value = {"live": {"mappings": mapping()}}
    index = OpenSearchIndex(client)
    for status in (201, 409):
        client.bulk.return_value = {"items": [{"create": {"status": status}}]}
        index.write("live", document(), create=True)
    client.bulk.return_value = {"items": [{"create": {"status": 400}}]}
    with pytest.raises(RuntimeError, match="bulk_failed"):
        index.write("live", document(), create=True)


@pytest.mark.parametrize("url", ["ftp://host", "http://user:secret@host", "bad"])
def test_unsafe_transport_config_rejected(url):
    with pytest.raises(ValueError):
        SearchSettings(opensearch_url=url)


def test_client_auth_tls_and_logging(monkeypatch):
    import logging

    import app.modules.search.infrastructure.opensearch as module

    constructor = Mock()
    monkeypatch.setattr(module, "OpenSearch", constructor)
    build_client(
        SearchSettings(
            opensearch_url="https://example.test",
            opensearch_username="search",
            opensearch_password="unit-only",
        )
    )
    assert constructor.call_args.kwargs["verify_certs"] is True
    assert constructor.call_args.kwargs["http_auth"] == ("search", "unit-only")
    assert logging.getLogger("opensearchpy.trace").level == logging.WARNING


def test_retry_confirmation_precedes_ack_and_failed_publish_requeues():
    import pika

    broker = Mock()
    delivery = (
        SimpleNamespace(delivery_tag=9),
        pika.BasicProperties(headers={}),
        json.dumps(envelope()).encode(),
    )
    broker.get.side_effect = [delivery, (None, None, None)]
    broker.depths.return_value = {"search.events": 0}
    projector = Mock()
    projector.apply.side_effect = RuntimeError("index_down")
    consumer = SearchConsumer(broker, projector)
    consumer.drain()
    names = [call[0] for call in broker.mock_calls]
    assert names.index("publish") < names.index("ack")
    assert broker.publish.call_args.args[:2] == ("talentflow.retry", "search.retry.1")
    broker.reset_mock()
    broker.get.side_effect = [delivery]
    broker.publish.side_effect = RuntimeError("broker_down")
    with pytest.raises(RuntimeError, match="republish_failed"):
        consumer.drain()
    broker.requeue.assert_called_once_with(9)
    broker.ack.assert_not_called()


def test_replay_resets_attempt_only_after_confirmed_publish():
    import pika

    from app.modules.search.infrastructure.replay import replay_dead_letters

    broker = Mock()
    props = pika.BasicProperties(
        headers={"x-tf-attempt": 3, "x-tf-failure": "exhausted", "keep": "v"}
    )
    broker.channel.basic_get.side_effect = [
        (SimpleNamespace(delivery_tag=7), props, b"body"),
        (None, None, None),
    ]
    assert replay_dead_letters(broker) == 1
    assert broker.publish.call_args.args[3].headers == {"keep": "v"}
    assert [call[0] for call in broker.mock_calls].index("publish") < [
        call[0] for call in broker.mock_calls
    ].index("ack")
    assert props.headers["x-tf-attempt"] == 3


def test_production_transport_cannot_use_local_exception():
    import base64
    import secrets

    from pydantic import SecretStr

    configuration = dict(
        app_env="production",
        key_service_backend="openbao",
        auth_mode="oidc_jwt",
        database_url="postgresql+psycopg://talentflow_app:unit-test-only-secret@db/talentflow",
        cors_allowed_origins="https://example.test",
        redis_url="redis://redis:6379/0",
        oidc_issuer="https://issuer.example.test",
        oidc_audience="api",
        oidc_jwks_url="https://issuer.example.test/keys",
        attachment_scan_mode="clamav",
        attachment_storage_root="/data/attachments",
        calendar_public_base_url="https://api.example.test",
        webhook_secret_keys=SecretStr("unit:" + base64.b64encode(secrets.token_bytes(32)).decode()),
        webhook_secret_active_key_id="unit",
    )
    with pytest.raises(ValueError, match="Non-local OpenSearch"):
        SearchSettings(**configuration, opensearch_url="http://index:9200")
    with pytest.raises(ValueError, match="Non-local OpenSearch"):
        SearchSettings(
            **configuration, opensearch_url="https://index:9200", opensearch_verify_certs=False
        )
    assert SearchSettings(
        **configuration, opensearch_url="https://index:9200"
    ).opensearch_verify_certs


def test_dashboard_and_collector_include_search_metrics():
    from pathlib import Path

    import yaml

    dashboard = json.loads(
        Path("observability/grafana/dashboards/talentflow-messaging.json").read_text()
    )
    assert any(panel["title"] == "Search projection" for panel in dashboard["panels"])
    queries = json.dumps(dashboard)
    for name in (
        "talentflow_search_projection_lag_seconds_bucket",
        "talentflow_search_stale_hits_total",
        "search.events",
        "search.dlq",
    ):
        assert name in queries
    config = yaml.safe_load(Path("observability/otel-collector.yaml").read_text())
    targets = config["receivers"]["prometheus/workers"]["config"]["scrape_configs"][0][
        "static_configs"
    ][0]["targets"]
    assert "search-worker:8006" in targets
