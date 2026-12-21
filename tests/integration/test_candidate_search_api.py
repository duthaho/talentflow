"""Unconditional API controls with a port fake; real DSL acceptance is in test_search_api_real."""

import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.search_router import search_index
from app.main import create_app
from app.modules.search.domain.query import SearchHits, SearchUnavailable
from app.shared.models import Membership, User
from app.shared.settings import Settings
from app.shared.tenant_context import bind_tenant
from tests.integration.test_tenant_rbac import bootstrap_tenant


@pytest.fixture
def api(request):
    app = create_app(
        "sqlite://",
        Settings(app_env="test", rate_limit_enabled=getattr(request, "param", False)),
    )
    state = SimpleNamespace(requests=[], unavailable=False, ids=[], matches={})

    def search(*, tenant_id, request):
        state.requests.append((tenant_id, request))
        if state.unavailable:
            raise SearchUnavailable("private query/index/shard details")
        return SearchHits(state.ids, {"stage": []}, len(state.ids), None, state.matches)

    app.dependency_overrides[search_index] = lambda: SimpleNamespace(search=search)
    with TestClient(app) as client:
        tenant = bootstrap_tenant(client, "search-a", "admin")
        other = bootstrap_tenant(client, "search-b", "other")
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": "admin"}
        req = client.post(
            "/v1/requisitions",
            headers=headers,
            json={"title": "Backend Engineer", "department": "Platform"},
        ).json()["id"]
        case = client.post(
            "/v1/candidate-cases",
            headers=headers,
            json={
                "requisition_id": req,
                "first_name": "Ha",
                "last_name": "Nguyen",
                "email": "ha@example.test",
            },
        ).json()["id"]
        with app.state.session_factory() as session:
            bind_tenant(session, tenant["id"])
            for role in ("hiring_manager", "auditor", "interviewer", "recruiter"):
                session.add(User(id=role))
                session.flush()
                session.add(Membership(tenant_id=tenant["id"], user_id=role, role=role))
            session.commit()
        state.ids = [case]
        yield SimpleNamespace(
            app=app, client=client, headers=headers, state=state, case=case, other=other, req=req
        )


def get(api, params=None, role="admin", **kwargs):
    return api.client.get(
        "/v1/candidate-search", headers={**api.headers, "X-Actor-Id": role}, params=params, **kwargs
    )


def test_name_email_lookup_hydration_masking_and_permissions(api):
    response = get(api, {"q": "Nguyen backend"})
    assert response.status_code == 200, response.text
    assert response.headers["Cache-Control"] == "private, no-store"
    request = api.state.requests[-1][1]
    assert {clause.word: clause.name_ids for clause in request.clauses} == {
        "nguyen": frozenset({api.case}),
        "backend": frozenset(),
    }
    assert response.json()["items"][0]["requisition"]["title"] == "Backend Engineer"
    assert get(api, {"q": "ha@example.test"}).json()["items"][0]["email"] == "ha@example.test"
    assert api.state.requests[-1][1].email_ids == frozenset({api.case})
    assert (
        get(api, {"q": "Nguyen"}, "hiring_manager").json()["items"][0]["email"]
        == "h***@example.test"
    )
    assert not api.state.requests[-1][1].include_recommendation
    count = len(api.state.requests)
    for params, role in (
        ({"q": "ha@example.test"}, "hiring_manager"),
        ({"recommendation": "hire"}, "auditor"),
        ({"q": "Nguyen"}, "interviewer"),
    ):
        assert get(api, params, role).status_code == 403
    assert len(api.state.requests) == count


@pytest.mark.parametrize(
    "role,full",
    [
        ("admin", True),
        ("recruiter", True),
        ("hiring_manager", False),
        ("auditor", False),
        ("interviewer", None),
    ],
)
def test_search_role_matrix(api, role, full):
    response = get(api, {"q": "Nguyen"}, role)
    if full is None:
        assert response.status_code == 403
        return
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["first_name"] == "Ha"
    assert item["email"] == ("ha@example.test" if full else "h***@example.test")
    assert not any(key.endswith(("_enc", "_bidx")) for key in item)


@pytest.mark.parametrize(
    "params",
    [
        {"q": "a b c d e f g h i j k"},
        {"q": "ha " * 11},
        {"q": "ha-" * 11},
        {"q": "ab\x00"},
        {"q": "--"},
        {"q": "x"},
        {"q": " "},
        {"q": "a" * 101},
        {"stage": "fake"},
        {"source": "fake"},
        {"offer_status": "fake"},
        {"recommendation": "fake"},
        {"cursor": "bad"},
        {"limit": 101},
        {"created_from": "2026-03-03", "created_to": "2026-01-01"},
        {"created_to": "9999-12-31"},
        {"requisition_id": "x" * 37},
    ],
)
def test_invalid_search_returns_private_422(api, params):
    response = get(api, params)
    assert response.status_code == 422, response.text
    assert response.headers["content-type"] == "application/problem+json"
    assert not api.state.requests
    assert "ab\x00" not in json.dumps(response.json())


def test_hydration_drops_foreign_missing_and_anonymized_ids_and_counts_stale(api):
    from datetime import UTC, datetime

    from sqlalchemy import update

    from app.modules.search.infrastructure.metrics import stale_hits
    from app.shared.models import CandidateCase

    api.state.ids = [api.case, "foreign", "missing"]
    before = stale_hits._value.get()
    assert len(get(api).json()["items"]) == 1
    assert stale_hits._value.get() - before == 2
    with api.app.state.session_factory.begin() as session:
        bind_tenant(session, api.headers["X-Tenant-Id"])
        session.execute(
            update(CandidateCase)
            .where(CandidateCase.id == api.case)
            .values(anonymized_at=datetime.now(UTC))
        )
    result = get(api).json()
    assert result["items"] == [] and result["total"] == 3


def test_unavailable_fixed_problem_and_other_endpoints_unchanged(api):
    api.state.unavailable = True
    response = get(api, {"q": "private-name"})
    assert response.status_code == 503
    assert response.json()["type"].endswith("#search-unavailable")
    assert response.json()["detail"] == "Search temporarily unavailable"
    for url in ("/v1/candidate-cases", "/v1/requisitions", "/v1/reports/pipeline", "/health/ready"):
        assert api.client.get(url, headers=api.headers).status_code == 200


def test_flag_off_tenant_a_on_tenant_b(api, tmp_path):
    from pathlib import Path

    from app.modules.feature_flags.infrastructure.openfeature import OpenFeatureFlags

    definitions = json.loads(Path("tests/fixtures/flags-on.json").read_text())
    definitions["flags"]["release.search.candidates"]["targeting"] = {
        "if": [{"==": [{"var": "tenant_id"}, api.headers["X-Tenant-Id"]]}, "off", None]
    }
    path = tmp_path / "search-flags.json"
    path.write_text(json.dumps(definitions))
    api.app.state.feature_flags.close()
    api.app.state.feature_flags = OpenFeatureFlags(
        Settings(feature_flags_provider="file", flagd_offline_flag_source_path=str(path))
    )
    assert get(api).status_code == 404
    api.state.ids = []
    assert (
        api.client.get(
            "/v1/candidate-search", headers={"X-Tenant-Id": api.other["id"], "X-Actor-Id": "other"}
        ).status_code
        == 200
    )


@pytest.mark.parametrize("api", [True], indirect=True)
def test_own_rate_limit_bucket_per_authenticated_actor(api):
    api.app.state.runtime_settings.rate_limit_requests_per_minute = 1
    first = get(api)
    assert first.status_code == 200
    assert "X-RateLimit-Remaining" in first.headers
    response = get(api)
    assert response.status_code == 429 and int(response.headers["Retry-After"]) > 0
    assert get(api, role="recruiter").status_code == 200
    assert api.client.get("/v1/candidate-cases", headers=api.headers).status_code == 200


def test_unauthenticated_search_still_consumes_ip_limit():
    app = create_app(
        "sqlite://",
        Settings(app_env="test", rate_limit_enabled=True, rate_limit_requests_per_minute=2),
    )
    with TestClient(app) as client:
        responses = [client.get("/v1/candidate-search") for _ in range(5)]
        assert [response.status_code for response in responses] == [403, 403, 429, 429, 429]
        assert responses[2].json()["type"].endswith("#rate-limited")
        assert int(responses[2].headers["Retry-After"]) > 0
        # Both paths consume the same IP budget, even before authentication.
        assert client.get("/v1/candidate-cases").status_code == 429


@pytest.mark.parametrize("api", [True], indirect=True)
@pytest.mark.parametrize("bucket", ["ip", "actor"])
def test_search_limiter_failure_has_fixed_search_unavailable_problem(api, monkeypatch, bucket):
    original = api.app.state.rate_limiter.consume

    def consume(key, **kwargs):
        actor_bucket = key.startswith("talentflow:rate-limit:candidate-search:")
        if actor_bucket == (bucket == "actor"):
            raise RuntimeError("private Redis connection details")
        return original(key, **kwargs)

    monkeypatch.setattr(api.app.state.rate_limiter, "consume", consume)
    response = get(api)
    assert response.status_code == 503
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"].endswith("#search-unavailable")
    assert response.json()["detail"] == "Search temporarily unavailable"
    assert "private" not in response.text
    assert not api.state.requests


def test_name_lookup_cap_and_truncation(api):
    from sqlalchemy import insert

    from app.modules.candidates.infrastructure.name_lookup import CandidateNameLookup
    from app.shared.models import CandidateCase

    with api.app.state.session_factory() as session:
        bind_tenant(session, api.headers["X-Tenant-Id"])
        session.info["key_service"] = api.app.state.key_service
        original = session.get(CandidateCase, api.case)
        # Only blind-index lookup is tested for these synthetic rows.
        session.execute(
            insert(CandidateCase),
            [
                dict(
                    id=f"match-{i:04}",
                    tenant_id=original.tenant_id,
                    requisition_id=original.requisition_id,
                    created_by="admin",
                    first_name_enc=original.first_name_enc,
                    last_name_enc=original.last_name_enc,
                    email_enc=original.email_enc,
                    email_bidx=i.to_bytes(32),
                    name_tokens_bidx=original.name_tokens_bidx,
                )
                for i in range(1000)
            ],
        )
        session.commit()
        names = CandidateNameLookup(session)
        ids, truncated = names.ids_for_words(
            api.headers["X-Tenant-Id"], ("nguyen", "missing"), cap=1000
        )
        assert truncated and len(ids["nguyen"]) == 1000 and not ids["missing"]
        _, truncated = names.ids_for_words(api.headers["X-Tenant-Id"], ("nguyen",), cap=1001)
        assert not truncated
    assert get(api, {"q": "Nguyen"}).json()["name_match_truncated"] is True


def test_default_client_unreachable_and_key_service_error_distinct(api, monkeypatch):
    from app.shared.crypto.ports import KeyServiceUnavailable

    api.app.dependency_overrides.clear()
    monkeypatch.setenv("OPENSEARCH_URL", "http://127.0.0.1:1")
    response = get(api)
    assert response.status_code == 503 and response.json()["type"].endswith("#search-unavailable")

    def missing_keys(*args, **kwargs):
        raise KeyServiceUnavailable()

    monkeypatch.setattr(api.app.state.key_service, "unwrap_deks", missing_keys)
    api.app.dependency_overrides[search_index] = lambda: SimpleNamespace(
        search=lambda **kwargs: SearchHits([api.case], {}, 1, None)
    )
    response = get(api)
    assert response.status_code == 503 and response.json()["type"].endswith(
        "#key-service-unavailable"
    )
