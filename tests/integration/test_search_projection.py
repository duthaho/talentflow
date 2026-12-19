"""Real OpenSearch + migrated APP-role Postgres + broker acceptance for ADR 018."""

import json
import os
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime
from threading import Event
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from opensearchpy import OpenSearch, RequestError
from opensearchpy.helpers import scan
from prometheus_client.parser import text_string_to_metric_families
from sqlalchemy import text, update
from sqlalchemy.orm import Session

import app.shared.models  # noqa: F401
from app.modules.candidates.persistence import CandidateCase, CandidateConsent
from app.modules.candidates.pii import CandidatePiiVault
from app.modules.interviews.persistence import Interview, InterviewFeedback
from app.modules.offers.persistence import Offer
from app.modules.organization.persistence import Requisition, Tenant, User
from app.modules.search.application.project import ProjectCandidate
from app.modules.search.application.rebuild import RebuildCandidates
from app.modules.search.infrastructure.opensearch import OpenSearchIndex, mapping
from app.modules.search.infrastructure.runtime import advisory_lock, build_search_sessions
from app.modules.search.infrastructure.state import SqlCandidateStateReader
from app.shared.crypto.memory import InMemoryKeyService
from app.shared.rabbitmq import RabbitBroker
from tests.postgres import isolated_schema, migrate_schema


def event(graph, kind="candidate_case.created.v1", case=None, tenant=None, **extra):
    case = case or graph.case
    source = {"candidate_case": "candidates", "interview": "interviews", "offer": "offers"}[
        kind.split(".")[0]
    ]
    return dict(
        id=str(uuid4()),
        tenantid=tenant or graph.tenant,
        subject=case,
        type=kind,
        source=f"urn:talentflow:{source}",
        specversion="1.0",
        datacontenttype="application/json",
        time=datetime.now(UTC).isoformat(),
        correlationid="synthetic",
        causationid="synthetic",
        data={"candidate_case_id": case, **extra},
    )


@pytest.fixture
def graph(request):
    required = (
        "DUTH66_TEST_OPENSEARCH_URL",
        "DUTH66_TEST_POSTGRES_URL",
        "DUTH66_TEST_RABBITMQ_URL",
    )
    if not all(os.getenv(name) for name in required):
        if os.getenv("DUTH66_TEST_STRICT") == "1":
            pytest.fail("search-integration requires every DUTH66_TEST_* service")
        pytest.skip("set DUTH66_TEST_* for disposable real-service acceptance")
    client = OpenSearch(os.environ["DUTH66_TEST_OPENSEARCH_URL"])
    assert not client.indices.exists_alias(name="candidates"), (
        "requires a dedicated disposable OpenSearch"
    )
    before = set(client.indices.get(index="candidates-v*", allow_no_indices=True))
    with isolated_schema(os.environ["DUTH66_TEST_POSTGRES_URL"]) as (setup, runtime):
        migrate_schema(setup)
        sessions = build_search_sessions(runtime.url.render_as_string(hide_password=False))
        tenant, other, case, foreign, req, foreign_req, user = [str(uuid4()) for _ in range(7)]
        order = getattr(request, "param", None)
        if order is not None:
            assert order in {"target-first", "target-last"}
            tenant, other = sorted((tenant, other), reverse=order == "target-last")
        service = InMemoryKeyService()
        service.provision_tenant_keys(tenant)
        service.provision_tenant_keys(other)
        canaries = ["Zqvcanary", "Emailcanary", "Consentcanary"]
        forbidden = list(canaries)
        with Session(setup) as session, session.begin():
            session.add_all([Tenant(id=t, name="Synthetic", slug=t) for t in (tenant, other)])
            session.add(User(id=user))
            session.flush()
            for t, r, c in ((tenant, req, case), (other, foreign_req, foreign)):
                session.add(
                    Requisition(
                        id=r,
                        tenant_id=t,
                        title="Backend Engineer",
                        department="Platform",
                        created_by=user,
                    )
                )
                session.flush()
                row = CandidateCase(id=c, tenant_id=t, requisition_id=r, created_by=user)
                vault = CandidatePiiVault(session, service)
                vault.add(
                    row,
                    first_name=canaries[0],
                    last_name="Nguyen",
                    email=f"{canaries[1]}@example.test",
                )
                consent = CandidateConsent(
                    candidate_case_id=c, tenant_id=t, version="v1", accepted_at=datetime.now(UTC)
                )
                consent.text_enc = vault._seal(
                    canaries[2], vault._key(row), "candidate_consents", "text_enc", t, c
                )
                session.add(consent)
                forbidden.extend([row.email_bidx.hex(), *(v.hex() for v in row.name_tokens_bidx)])
        index = OpenSearchIndex(client)
        reader = SqlCandidateStateReader(sessions)
        g = SimpleNamespace(
            client=client,
            index=index,
            reader=reader,
            sessions=sessions,
            setup=setup,
            tenant=tenant,
            other=other,
            case=case,
            foreign=foreign,
            req=req,
            user=user,
            keys=service,
            forbidden=forbidden,
            url=runtime.url.render_as_string(hide_password=False),
        )
        g.projector = ProjectCandidate(reader, index)
        try:
            yield g
        finally:
            sessions.kw["bind"].dispose()
            owned = set(client.indices.get(index="candidates-v*", allow_no_indices=True)) - before
            for name in owned:
                client.indices.delete(index=name)
            client.close()


def source(graph, case=None, index="candidates", tenant=None):
    graph.client.indices.refresh(index=index)
    return graph.client.get(index=index, id=case or graph.case, routing=tenant or graph.tenant)[
        "_source"
    ]


def assert_private(graph):
    for name, info in graph.client.indices.get(index="candidates-v*").items():
        assert set(info["mappings"]["properties"]) == set(mapping()["properties"])
        docs = list(scan(graph.client, index=name, query={"query": {"match_all": {}}}))
        serialized = json.dumps([info["mappings"], docs]).lower()
        for token in graph.forbidden:
            assert token.lower() not in serialized
            assert (
                graph.client.search(
                    index=name,
                    body={
                        "query": {"multi_match": {"query": token, "fields": ["*"], "lenient": True}}
                    },
                )["hits"]["total"]["value"]
                == 0
            )


def test_bootstrap_live_projection_canaries_and_retained_index(graph):
    first = RebuildCandidates(graph.reader, graph.index).run()
    graph.projector.apply(event(graph))
    graph.projector.apply(event(graph, tenant=graph.other, case=graph.foreign))
    graph.index.refresh(first)
    assert_private(graph)
    second = RebuildCandidates(graph.reader, graph.index).run()
    assert graph.index.members("candidates") == [second]
    assert set(graph.index.members("candidates-sync")) == {first, second}
    assert_private(graph)
    with pytest.raises(RequestError):
        graph.client.index(index=second, id="bad", body={"first_name": "forbidden"})
    # Forged/misrouted deletion cannot delete another tenant's document.
    graph.projector.apply(event(graph, "candidate_case.erased.v1", case=graph.foreign))
    assert source(graph, graph.foreign, tenant=graph.other)["tenant_id"] == graph.other
    graph.projector.apply(event(graph, "candidate_case.erased.v1"))
    for index in (first, second):
        assert not graph.client.exists(index=index, id=graph.case, routing=graph.tenant)
    # Old triggers cannot resurrect an anonymized case.
    with Session(graph.setup) as session, session.begin():
        session.execute(
            update(CandidateCase)
            .where(CandidateCase.id == graph.case)
            .values(anonymized_at=datetime.now(UTC))
        )
    graph.projector.apply(event(graph))
    for index in (first, second):
        assert not graph.client.exists(index=index, id=graph.case, routing=graph.tenant)


def test_app_role_snapshot_and_single_projector(graph):
    with graph.reader.snapshot(graph.tenant) as state:
        assert state.document(graph.foreign, datetime.now(UTC)) is None
        assert state.document(graph.case, datetime.now(UTC)).tenant_id == graph.tenant
        assert state.session.scalar(text("SHOW transaction_isolation")) == "repeatable read"
        assert state.session.scalar(text("SHOW transaction_read_only")) == "on"
        assert state.session.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname=current_user")
        ).one() == (False, False)
    with pytest.raises(RuntimeError, match="NOBYPASSRLS"):
        build_search_sessions(os.environ["MIGRATION_DATABASE_URL"])
    with advisory_lock(graph.sessions.kw["bind"], "search-projector"):
        with pytest.raises(RuntimeError, match="lock_unavailable"):
            with advisory_lock(graph.sessions.kw["bind"], "search-projector"):
                pytest.fail("second projector acquired the lock")


@pytest.mark.parametrize("erase", [False, True])
@pytest.mark.parametrize("graph", ["target-first", "target-last"], indirect=True)
def test_barrier_rebuild_races_and_concurrent_reader(graph, erase, monkeypatch):
    first = RebuildCandidates(graph.reader, graph.index).run()
    read, release, stop, observed = Event(), Event(), Event(), Event()
    held_document = None
    failures = []
    creates, deletes = [], []
    original_bulk = graph.client.bulk
    original_delete = graph.client.delete_by_query

    def observe_bulk(*args, **kwargs):
        response = original_bulk(*args, **kwargs)
        for item in response["items"]:
            created = item.get("create", {})
            if created.get("_id") == graph.case:
                creates.append((created["_index"], created["status"]))
        return response

    def observe_delete(*args, **kwargs):
        response = original_delete(*args, **kwargs)
        filters = kwargs["body"]["query"]["bool"]["filter"]
        if {"ids": {"values": [graph.case]}} in filters:
            deletes.append((kwargs["index"], response["deleted"]))
        return response

    monkeypatch.setattr(graph.client, "bulk", observe_bulk)
    monkeypatch.setattr(graph.client, "delete_by_query", observe_delete)

    def barrier(point, document=None):
        nonlocal held_document
        if (
            point == "bulk_read"
            and held_document is None
            and document is not None
            and document.tenant_id == graph.tenant
            and document.candidate_case_id == graph.case
        ):
            held_document = document
            read.set()
            assert release.wait(15)
        if point == "pre_swap":
            # Commit and project at the alias-swap boundary, after reconciliation.
            with Session(graph.setup) as session, session.begin():
                session.execute(
                    update(CandidateCase)
                    .where(CandidateCase.id == graph.foreign)
                    .values(stage="screening")
                )
            graph.projector.apply(
                event(
                    graph, "candidate_case.stage_changed.v1", case=graph.foreign, tenant=graph.other
                )
            )

    def queries():
        while not stop.is_set():
            try:
                response = graph.client.search(
                    index="candidates", body={"query": {"ids": {"values": [graph.foreign]}}}
                )
                assert response["hits"]["total"]["value"] == 1
                observed.set()
            except Exception as error:
                failures.append(type(error).__name__)

    with ThreadPoolExecutor(max_workers=2) as pool:
        query = pool.submit(queries)
        try:
            assert observed.wait(10)
            rebuild = pool.submit(RebuildCandidates(graph.reader, graph.index, barrier).run)
            assert read.wait(10)
            assert held_document.tenant_id == graph.tenant
            assert held_document.candidate_case_id == graph.case
            assert held_document.stage == "applied"
            new_case = str(uuid4())
            with Session(graph.setup) as session, session.begin():
                CandidatePiiVault(session, graph.keys).add(
                    CandidateCase(
                        id=new_case,
                        tenant_id=graph.tenant,
                        requisition_id=graph.req,
                        created_by=graph.user,
                    ),
                    first_name="Newcanary",
                    last_name="Nguyen",
                    email=f"{new_case}@example.test",
                )
                session.execute(
                    update(CandidateCase)
                    .where(CandidateCase.id == graph.case)
                    .values(
                        **(
                            {"anonymized_at": datetime.now(UTC)}
                            if erase
                            else {"stage": "interview"}
                        )
                    )
                )
            graph.projector.apply(
                event(
                    graph,
                    "candidate_case.erased.v1" if erase else "candidate_case.stage_changed.v1",
                )
            )
            graph.projector.apply(event(graph, case=new_case))
            release.set()
            second = rebuild.result(timeout=30)
            assert source(graph, new_case)["candidate_case_id"] == new_case
            assert source(graph, graph.foreign, tenant=graph.other)["stage"] == "screening"
            if erase:
                assert creates == [(second, 201)], "stale snapshot must recreate the erased case"
                assert (second, 1) in deletes, "reconciliation must delete that stale create"
                assert not graph.client.exists(index=second, id=graph.case, routing=graph.tenant)
            else:
                assert creates == [(second, 409)], "stale create must conflict with live state"
                assert source(graph)["stage"] == "interview"
            assert graph.index.members("candidates-previous") == [first]
        finally:
            release.set()
            stop.set()
            query.result(timeout=10)
    assert not failures


def test_failed_rebuild_orphan_cleanup_and_rollback(graph):
    first = RebuildCandidates(graph.reader, graph.index).run()

    def fail(point, document=None):
        if point == "pre_swap":
            raise RuntimeError("injected failure")

    with pytest.raises(RuntimeError, match="injected"):
        RebuildCandidates(graph.reader, graph.index, fail).run()
    assert graph.index.members("candidates") == [first]
    assert len(graph.index.members("candidates-sync")) == 2
    second = RebuildCandidates(graph.reader, graph.index).run()
    assert len(graph.client.indices.get(index="candidates-v*")) == 2
    # Roll back through the same atomic swap while keeping both indices synced.
    graph.index.swap(first)
    assert graph.index.members("candidates") == [first]
    assert graph.index.members("candidates-previous") == [second]


def wait_for(check, *, seconds=15):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            result = check()
            if result:
                return result
        except (httpx.HTTPError, ConnectionError):
            pass
        Event().wait(0.01)
    raise AssertionError("real-service acceptance deadline exceeded")


@contextmanager
def worker(graph, tmp_path):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith(("OPENBAO_", "WORKER_DATABASE"))
    }
    env.update(
        DATABASE_URL=graph.url,
        OPENSEARCH_URL=os.environ["DUTH66_TEST_OPENSEARCH_URL"],
        RABBITMQ_URL=os.environ["DUTH66_TEST_RABBITMQ_URL"],
        SEARCH_PROBE_PORT=str(port),
        WORKER_POLL_SECONDS="0.05",
        WORKER_MAX_BACKOFF_SECONDS="0.1",
        APP_ENV="test",
    )
    with (tmp_path / "search-worker.log").open("w+") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "app.workers.search"], env=env, stdout=log, stderr=log
        )
        try:
            wait_for(
                lambda: (
                    httpx.get(f"http://127.0.0.1:{port}/health/ready", timeout=1).status_code == 200
                ),
                seconds=30,
            )
            yield f"http://127.0.0.1:{port}"
        finally:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            log.seek(0)
            print(log.read())


def test_real_worker_events_freshness_metrics_and_erasure(graph, tmp_path):
    broker = RabbitBroker(os.environ["DUTH66_TEST_RABBITMQ_URL"], consumer="search")
    lags = []
    with worker(graph, tmp_path) as probe:
        try:
            interview, offer = str(uuid4()), str(uuid4())
            with Session(graph.setup) as session, session.begin():
                session.add(
                    Interview(
                        id=interview,
                        tenant_id=graph.tenant,
                        candidate_case_id=graph.case,
                        interviewer_id=graph.user,
                        scheduled_at=datetime.now(UTC),
                        created_by=graph.user,
                    )
                )
            broker.publish_event(event(graph, "interview.scheduled.v1", interview_id=interview))
            with Session(graph.setup) as session, session.begin():
                session.add(
                    InterviewFeedback(
                        id=str(uuid4()),
                        tenant_id=graph.tenant,
                        interview_id=interview,
                        interviewer_id=graph.user,
                        score=4,
                        recommendation="hire",
                        comments="Feedbackcanary",
                    )
                )
                session.add(
                    Offer(
                        id=offer,
                        tenant_id=graph.tenant,
                        candidate_case_id=graph.case,
                        title="Engineer",
                        annual_salary=100000,
                        currency="USD",
                        created_by=graph.user,
                    )
                )
            broker.publish_event(
                event(graph, "interview.feedback_submitted.v1", interview_id=interview)
            )
            broker.publish_event(event(graph, "offer.created.v1", offer_id=offer))

            def aggregate_visible():
                hits = graph.client.search(
                    index="candidates", body={"query": {"ids": {"values": [graph.case]}}}
                )["hits"]["hits"]
                return (
                    hits
                    and hits[0]["_source"]["latest_recommendation"] == "hire"
                    and hits[0]["_source"]["offer_status"] == "pending_approval"
                )

            wait_for(aggregate_visible)
            with Session(graph.setup) as session, session.begin():
                session.execute(update(Offer).where(Offer.id == offer).values(status="approved"))
            approval = event(graph, "offer.approval_recorded.v1", offer_id=offer)
            del approval["data"]["candidate_case_id"]
            broker.publish_event(approval)

            def approved():
                hits = graph.client.search(
                    index="candidates", body={"query": {"ids": {"values": [graph.case]}}}
                )["hits"]["hits"]
                return hits and hits[0]["_source"]["offer_status"] == "approved"

            wait_for(approved)
            # A warmed stack; each event follows a committed change and must be
            # visible without explicit refresh or synchronous projector calls.
            for number in range(100):
                with Session(graph.setup) as session, session.begin():
                    session.execute(
                        update(CandidateCase)
                        .where(CandidateCase.id == graph.case)
                        .values(stage=f"phase-{number}")
                    )
                kind = (
                    "candidate_case.created.v1",
                    "candidate_case.stage_changed.v1",
                    "interview.scheduled.v1",
                    "interview.feedback_submitted.v1",
                    "offer.approval_recorded.v1",
                )[number % 5]
                message = event(graph, kind, offer_id=str(uuid4()))
                started = time.monotonic()
                broker.publish_event(message)

                def visible(number=number):
                    hits = graph.client.search(
                        index="candidates", body={"query": {"ids": {"values": [graph.case]}}}
                    )["hits"]["hits"]
                    return hits and hits[0]["_source"]["stage"] == f"phase-{number}"

                wait_for(visible, seconds=5)
                lags.append(time.monotonic() - started)
            # Duplicate/reordered triggers re-read the final state.
            broker.publish_event(message)
            broker.publish_event(event(graph))
            wait_for(lambda: broker.depths()["search.events"] == 0)
            assert source(graph)["stage"] == "phase-99"
            metrics = httpx.get(probe + "/metrics").text
            for name in (
                "talentflow_search_projection_lag_seconds_bucket",
                "talentflow_search_stale_hits_total",
                'queue="search.events"',
                'consumer="search"',
            ):
                assert name in metrics
            samples = [
                sample
                for family in text_string_to_metric_families(metrics)
                for sample in family.samples
            ]
            count = next(
                sample.value
                for sample in samples
                if sample.name == "talentflow_search_projection_lag_seconds_count"
            )
            below_five = next(
                sample.value
                for sample in samples
                if sample.name == "talentflow_search_projection_lag_seconds_bucket"
                and sample.labels["le"] == "5.0"
            )
            assert count >= 100 and below_five / count >= 0.95
            print(f"Projection lag: n={int(count)}, fraction <=5s={below_five / count:.3f}")
            with Session(graph.setup) as session, session.begin():
                session.execute(
                    update(CandidateCase)
                    .where(CandidateCase.id == graph.case)
                    .values(anonymized_at=datetime.now(UTC))
                )
            broker.publish_event(event(graph, "candidate_case.erased.v1"))
            wait_for(
                lambda: (
                    not graph.client.exists(index="candidates", id=graph.case, routing=graph.tenant)
                )
            )
            p95 = sorted(lags)[94]
            print(f"Search visibility: n={len(lags)} p95={p95:.3f}s max={max(lags):.3f}s")
            assert p95 < 5
        finally:
            broker.close()
