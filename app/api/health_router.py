from fastapi import Request, status
from sqlalchemy import text

from app.api.routing import APIRouter
from app.shared.crypto.ports import KeyServiceUnavailable
from app.shared.observability import prometheus_response
from app.shared.problem_details import problem_response, problem_type

router = APIRouter()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/live", tags=["operations"])
def liveness() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/ready", tags=["operations"])
def readiness(request: Request):
    try:
        with request.app.state.session_factory() as session:
            session.execute(text("SELECT 1"))
        request.app.state.rate_limiter.ping()
    except Exception:
        return problem_response(
            request,
            status=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Service is unavailable",
            type_uri=problem_type("service-unavailable"),
        )
    checks = {"database": "up", "redis": "up", "key_service": "up"}
    try:
        request.app.state.key_service.ping()
    except KeyServiceUnavailable:
        checks["key_service"] = "down"
    return {"status": "degraded" if checks["key_service"] == "down" else "ok", "checks": checks}


@router.get("/metrics", include_in_schema=False, tags=["operations"])
def metrics():
    return prometheus_response()
