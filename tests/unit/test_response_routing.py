import threading

from fastapi import FastAPI, Response
from fastapi.testclient import TestClient
from pydantic import BaseModel, field_validator

from app.api.routing import APIRouter


def test_sync_work_stays_off_loop_but_response_validation_does_not_queue_a_worker():
    threads = {}

    class Result(BaseModel):
        value: int

        @field_validator("value")
        @classmethod
        def validated(cls, value):
            threads["validation"] = threading.get_ident()
            return value

    router = APIRouter()

    @router.post("/result", response_model=Result, status_code=201)
    def result(response: Response):
        threads["endpoint"] = threading.get_ident()
        response.headers["ETag"] = '"v1"'
        return {"value": "42", "private": "must be filtered"}

    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:

        async def loop_thread():
            return threading.get_ident()

        loop = client.portal.call(loop_thread)
        response = client.post("/result")
        assert response.status_code == 201
        assert response.json() == {"value": 42}
        assert response.headers["etag"] == '"v1"'
        assert threads["endpoint"] != loop
        assert threads["validation"] == loop
        assert "201" in client.get("/openapi.json").json()["paths"]["/result"]["post"]["responses"]


def test_invalid_responses_still_fail_and_async_response_objects_pass_through():
    class Result(BaseModel):
        value: int

    router = APIRouter()

    @router.get("/invalid", response_model=Result)
    def invalid():
        return {"value": "invalid"}

    @router.get("/async")
    async def direct():
        return Response("calendar", media_type="text/calendar", headers={"X-Test": "kept"})

    app = FastAPI()
    app.include_router(router)
    with TestClient(app, raise_server_exceptions=False) as client:
        assert client.get("/invalid").status_code == 500
        response = client.get("/async")
        assert response.text == "calendar"
        assert response.headers["content-type"].startswith("text/calendar")
        assert response.headers["x-test"] == "kept"


def test_postponed_endpoint_annotations_resolve_in_the_original_namespace():
    class Payload(BaseModel):
        value: int

    namespace = {"Payload": Payload}
    exec("def endpoint(payload: 'Payload') -> 'Payload': return payload", namespace)
    router = APIRouter()
    router.add_api_route("/typed", namespace["endpoint"], methods=["POST"])
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as client:
        assert client.post("/typed", json={"value": 42}).json() == {"value": 42}
        assert client.post("/typed", json={"value": "invalid"}).status_code == 422
