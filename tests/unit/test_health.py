from fastapi.testclient import TestClient

from app.main import create_app
from app.shared.problem_details import PROBLEM_TYPE_BASE
from app.shared.settings import Settings


def test_health_reports_service_status() -> None:
    with TestClient(create_app("sqlite://")) as client:
        response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_cors_allows_only_configured_origin() -> None:
    app = create_app(
        "sqlite://",
        app_settings=Settings(cors_allowed_origins="https://console.example.test"),
    )
    with TestClient(app) as client:
        allowed = client.options(
            "/health",
            headers={
                "Origin": "https://console.example.test",
                "Access-Control-Request-Method": "GET",
            },
        )
        denied = client.options(
            "/health",
            headers={
                "Origin": "https://untrusted.example.test",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == "https://console.example.test"
    assert denied.status_code == 400


def test_liveness_readiness_and_metrics_expose_operational_signals() -> None:
    with TestClient(create_app("sqlite://")) as client:
        live = client.get("/health/live")
        ready = client.get("/health/ready")
        metrics = client.get("/metrics")

    assert live.json() == {"status": "ok"}
    assert ready.json() == {
        "status": "ok",
        "checks": {"database": "up", "redis": "up", "key_service": "up"},
    }
    assert metrics.status_code == 200
    assert "talentflow_http_requests_total" in metrics.text


def test_readiness_failure_returns_problem_details() -> None:
    app = create_app("sqlite://")
    with TestClient(app) as client:

        def unavailable() -> None:
            raise RuntimeError("rate limiter is unavailable")

        app.state.rate_limiter.ping = unavailable
        response = client.get("/health/ready")

    assert response.status_code == 503
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["type"] == f"{PROBLEM_TYPE_BASE}service-unavailable"
    assert response.json()["correlation_id"] == response.headers["x-correlation-id"]


def test_rate_limiter_returns_429_and_standard_headers() -> None:
    app = create_app(
        "sqlite://",
        app_settings=Settings(rate_limit_requests_per_minute=1),
    )
    with TestClient(app) as client:
        first = client.get("/unmapped")
        limited = client.get("/unmapped")

    assert first.status_code == 404
    assert first.headers["x-ratelimit-remaining"] == "0"
    assert limited.status_code == 429
    assert limited.headers["retry-after"]
