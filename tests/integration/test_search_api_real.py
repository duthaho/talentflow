"""DUTH-273: fixture T/N through the HTTP API, APP-role RLS and real OpenSearch."""

import json
import os
import subprocess
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update
from sqlalchemy.orm import Session, sessionmaker

from app.api.search_router import search_index
from app.main import create_app
from app.modules.candidates.persistence import CandidateCase
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.interviews.persistence import Interview, InterviewFeedback
from app.modules.notifications.application.outbox_publisher import OutboxPublisher
from app.modules.offers.persistence import Offer
from app.modules.organization.persistence import Membership, Requisition, User
from app.modules.retention.infrastructure.sqlalchemy_repository import SqlAlchemyRetentionRepository
from app.modules.search.application.rebuild import RebuildCandidates
from app.modules.search.infrastructure.query_index import OpenSearchCandidateIndex
from app.shared.rabbitmq import RabbitBroker
from app.shared.settings import Settings
from tests.integration.test_search_projection import graph as graph  # noqa: F401
from tests.integration.test_search_projection import wait_for, worker


@pytest.fixture
def real_api(graph):
    lan, minh, designer = [str(uuid4()) for _ in range(3)]
    with Session(graph.setup) as session, session.begin():
        vault = CandidatePiiVault(session, graph.keys)
        ha = session.get(CandidateCase, graph.case)
        vault._write_fields(
            ha, vault._key(ha), first_name="Ha", last_name="Nguyen", email="ha@example.test"
        )
        ha.stage, ha.source = "screening", "careers"
        session.add(
            Requisition(
                id=designer,
                tenant_id=graph.tenant,
                title="Designer",
                department="Creative",
                created_by=graph.user,
            )
        )
        session.flush()
        for case, first, last, req in (
            (lan, "Lan", "Nguyen", designer),
            (minh, "Minh", "Tran", graph.req),
        ):
            vault.add(
                CandidateCase(
                    id=case,
                    tenant_id=graph.tenant,
                    requisition_id=req,
                    created_by=graph.user,
                    stage="applied" if case == lan else "screening",
                ),
                first_name=first,
                last_name=last,
                email=f"{first.lower()}@example.test",
            )
        for tenant in (graph.tenant, graph.other):
            session.add(Membership(tenant_id=tenant, user_id=graph.user, role="tenant_admin"))
        for role in ("hiring_manager", "interviewer"):
            session.add(User(id=role))
            session.flush()
            session.add(Membership(tenant_id=graph.tenant, user_id=role, role=role))
        session.add(
            Offer(
                tenant_id=graph.tenant,
                candidate_case_id=graph.case,
                title="Engineer",
                annual_salary=100000,
                currency="USD",
                created_by=graph.user,
                status="approved",
            )
        )
        interview = Interview(
            tenant_id=graph.tenant,
            candidate_case_id=graph.case,
            interviewer_id=graph.user,
            scheduled_at=datetime.now(UTC),
            created_by=graph.user,
        )
        session.add(interview)
        session.flush()
        session.add(
            InterviewFeedback(
                tenant_id=graph.tenant,
                interview_id=interview.id,
                interviewer_id=graph.user,
                score=4,
                recommendation="hire",
                comments="Synthetic fixture",
            )
        )
    RebuildCandidates(graph.reader, graph.index).run()
    app = create_app(graph.url, Settings(app_env="test", rate_limit_enabled=False))
    app.state.key_service.close()
    app.state.key_service = graph.keys
    app.dependency_overrides[search_index] = lambda: OpenSearchCandidateIndex(graph.client)
    with TestClient(app) as client:
        yield SimpleNamespace(
            app=app,
            client=client,
            graph=graph,
            ha=graph.case,
            lan=lan,
            minh=minh,
            designer=designer,
            headers={"X-Tenant-Id": graph.tenant, "X-Actor-Id": graph.user},
        )


def search(api, params=None, headers=None):
    response = api.client.get("/v1/candidate-search", headers=headers or api.headers, params=params)
    assert response.status_code == 200, response.text
    return response.json()


def ids(result):
    return {item["id"] for item in result["items"]}


def test_fixture_n_per_word_typo_accent_name_parity_and_email(real_api, monkeypatch):
    api = real_api
    for q, expected in (
        ("Nguyen backend", {api.ha}),
        ("Nguyen", {api.ha, api.lan}),
        ("backend", {api.ha, api.minh}),
        ("backend engneer", {api.ha, api.minh}),
        ("platfórm", {api.ha, api.minh}),
        ("Ha Nguyen", {api.ha}),
        ("Nguyén", set()),
    ):
        result = search(api, {"q": q})
        assert ids(result) == expected
        assert result["total"] == len(expected)
    assert search(api, {"q": "Nguyen backend"})["items"][0]["matched_on"] == ["name", "requisition"]
    listed = api.client.get(
        "/v1/candidate-cases", headers=api.headers, params={"q": "Nguyen"}
    ).json()
    assert ids(listed) == ids(search(api, {"q": "Nguyen"}))
    bodies = []
    original = api.graph.client.search

    def capture(**kwargs):
        bodies.append(kwargs["body"])
        return original(**kwargs)

    monkeypatch.setattr(api.graph.client, "search", capture)
    result = search(api, {"q": "ha@example.test"})
    assert ids(result) == {api.ha} and result["items"][0]["email"] == "ha@example.test"
    assert bodies[-1]["query"]["bool"]["must"] == [{"ids": {"values": [api.ha], "_name": "email"}}]
    assert "ha@example.test" not in json.dumps(bodies)
    manager = {**api.headers, "X-Actor-Id": "hiring_manager"}
    result = search(api, {"q": "Nguyen"}, manager)
    assert "recommendation" not in result["facets"]
    assert "latest_recommendation" not in json.dumps(bodies[-1])
    assert all(item["email"].split("@")[0].endswith("***") for item in result["items"])
    for params, role in (
        ({"q": "ha@example.test"}, "hiring_manager"),
        ({"recommendation": "hire"}, "hiring_manager"),
        ({"q": "Nguyen"}, "interviewer"),
    ):
        assert (
            api.client.get(
                "/v1/candidate-search", headers={**api.headers, "X-Actor-Id": role}, params=params
            ).status_code
            == 403
        )
    assert (
        api.client.get(
            "/v1/candidate-search",
            headers=api.headers,
            params={"q": "aa bb cc dd ee ff gg hh ii jj kk"},
        ).status_code
        == 422
    )


def test_fixture_t_items_totals_every_facet_and_filters(real_api):
    api = real_api
    for params, expected in (
        ({}, {api.ha, api.lan, api.minh}),
        ({"q": "backend"}, {api.ha, api.minh}),
        ({"q": "backend", "tenant_id": api.graph.other}, {api.ha, api.minh}),
        ({"q": "Nguyen"}, {api.ha, api.lan}),
        ({"q": "backend", "source": "careers"}, {api.ha}),
    ):
        result = search(api, params)
        assert ids(result) == expected and result["total"] == len(expected)
        for name, buckets in result["facets"].items():
            if name != "source" or "source" not in params:
                assert sum(bucket["count"] for bucket in buckets) == (
                    len(expected) if name != "recommendation" else int(api.ha in expected)
                )
            assert all(bucket["count"] <= 3 for bucket in buckets)
        assert all(
            bucket["value"] in {api.graph.req, api.designer}
            for bucket in result["facets"]["requisition"]
        )
    with Session(api.graph.setup) as session:
        foreign_req = session.get(CandidateCase, api.graph.foreign).requisition_id
    # Requisition is self-excluding, so only that facet retains A's counts.
    for q in (None, "backend", "Nguyen"):
        result = search(api, {"requisition_id": foreign_req, **({"q": q} if q else {})})
        assert result["items"] == [] and result["total"] == 0
        assert all(
            not buckets for name, buckets in result["facets"].items() if name != "requisition"
        )
        assert sum(b["count"] for b in result["facets"]["requisition"]) == (3 if q is None else 2)
    result = search(api, [("stage", "screening"), ("stage", "applied"), ("source", "careers")])
    assert ids(result) == {api.ha}
    assert {b["value"]: b["count"] for b in result["facets"]["source"]} == {
        "staff": 2,
        "careers": 1,
    }
    assert ids(search(api, {"offer_status": "approved", "recommendation": "hire"})) == {api.ha}
    assert search(api, {"created_from": "2000-01-01", "created_to": "2000-01-01"})["total"] == 0
    assert (
        search(
            api,
            {
                "created_from": datetime.now(UTC).date().isoformat(),
                "created_to": datetime.now(UTC).date().isoformat(),
            },
        )["total"]
        == 3
    )


def test_real_cursor_paging_scope_and_foreign_id_hydration(real_api):
    api = real_api
    pages = []
    cursor = None
    for _ in range(3):
        result = search(api, {"limit": 1, **({"cursor": cursor} if cursor else {})})
        pages.extend(result["items"])
        cursor = result["next_cursor"]
    assert {item["id"] for item in pages} == {api.ha, api.lan, api.minh}
    assert cursor is None
    first = search(api, {"q": "backend", "limit": 1})
    next_page = search(api, {"q": "backend", "limit": 1, "cursor": first["next_cursor"]})
    assert ids(first).isdisjoint(ids(next_page)) and len(ids(first) | ids(next_page)) == 2
    foreign_page = search(
        api,
        {"q": "backend", "cursor": first["next_cursor"]},
        {**api.headers, "X-Tenant-Id": api.graph.other},
    )
    assert ids(foreign_page) <= {api.graph.foreign} and foreign_page["total"] == 1
    # A poisoned A-index document contains a real B ID. RLS rejects hydration.
    index = api.graph.index.members("candidates")[0]
    with api.graph.reader.snapshot(api.graph.other) as state:
        document = state.document(api.graph.foreign, datetime.now(UTC)).source_fields()
    document["tenant_id"] = api.graph.tenant
    api.graph.client.index(
        index=index, id=api.graph.foreign, routing=api.graph.tenant, body=document, refresh=True
    )
    result = search(api)
    assert result["total"] == 4 and ids(result) == {api.ha, api.lan, api.minh}


def test_retention_outbox_relay_worker_removes_case_from_api(real_api, tmp_path):
    api = real_api
    broker = RabbitBroker(os.environ["DUTH66_TEST_RABBITMQ_URL"], consumer="search")
    with worker(api.graph, tmp_path):
        try:
            assert api.ha in ids(search(api))
            with Session(api.graph.setup) as session, session.begin():
                session.execute(
                    update(CandidateCase)
                    .where(CandidateCase.id == api.ha)
                    .values(stage="rejected", terminal_at=datetime.now(UTC) - timedelta(days=10))
                )
                repo = SqlAlchemyRetentionRepository(
                    session, attachment_storage=SimpleNamespace(delete=lambda **kwargs: None)
                )
                repo.set_policy(tenant_id=api.graph.tenant, retention_days=1)
                session.flush()
                assert repo.purge_due(tenant_id=api.graph.tenant, now=datetime.now(UTC)) == [api.ha]
            assert (
                OutboxPublisher(sessionmaker(bind=api.graph.setup), broker).publish_pending() == 1
            )
            wait_for(lambda: search(api)["total"] == 2)
            assert ids(search(api)) == {api.lan, api.minh}
        finally:
            broker.close()


def test_real_stopped_search_fixed_503_readiness_recovery_and_missing_alias(real_api):
    api = real_api
    container = os.environ.get("DUTH66_TEST_OPENSEARCH_CONTAINER")
    if not container:
        pytest.fail("search acceptance requires its owned OpenSearch container handle")
    before = api.client.get("/health/ready").json()
    subprocess.run(["docker", "stop", container], check=True, capture_output=True)
    try:
        response = api.client.get(
            "/v1/candidate-search", headers=api.headers, params={"q": "PrivateName"}
        )
        assert response.status_code == 503 and response.json()["type"].endswith(
            "#search-unavailable"
        )
        assert response.json()["detail"] == "Search temporarily unavailable"
        for url in ("/v1/candidate-cases", "/v1/requisitions", "/v1/reports/pipeline"):
            assert api.client.get(url, headers=api.headers).status_code == 200
        assert api.client.get("/health/ready").json() == before
    finally:
        subprocess.run(["docker", "start", container], check=True, capture_output=True)
        wait_for(
            lambda: (
                httpx.get(os.environ["DUTH66_TEST_OPENSEARCH_URL"], timeout=1).status_code == 200
            ),
            # Cold JVM restart on a shared runner can exceed a minute. This is
            # recovery readiness, not the separate five-second projection SLO.
            seconds=180,
        )
        health = api.graph.client.cluster.health(
            wait_for_status="yellow", timeout="30s", request_timeout=35
        )
        assert not health["timed_out"]
    assert search(api)["total"] == 3
    api.app.dependency_overrides[search_index] = lambda: OpenSearchCandidateIndex(
        api.graph.client, "missing-alias"
    )
    assert api.client.get("/v1/candidate-search", headers=api.headers).status_code == 503
