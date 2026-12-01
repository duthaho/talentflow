import asyncio
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.modules.organization.persistence import Membership
from app.shared.settings import Settings
from tests.integration.test_candidate_attachments import _create_candidate
from tests.integration.test_tenant_rbac import bootstrap_tenant


@pytest.fixture
def uploads(tmp_path):
    app = create_app(
        "sqlite://",
        Settings(app_env="test", attachment_storage_root=str(tmp_path), rate_limit_enabled=False),
    )
    with TestClient(app) as client:
        tenant = bootstrap_tenant(client, "framing", "admin")
        headers = {"X-Tenant-Id": tenant["id"], "X-Actor-Id": "admin"}
        candidate = _create_candidate(client, headers)
        with app.state.session_factory() as session:
            session.add(Membership(tenant_id=tenant["id"], user_id="auditor", role="auditor"))
            session.commit()
        yield app, client, headers, f"/v1/candidate-cases/{candidate['id']}/attachments"


def send_stream(app, url, headers, chunks):
    async def send():
        async def body():
            for chunk in chunks:
                yield chunk

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://testserver"
        ) as client:
            request = client.build_request("POST", url, headers=headers, content=body())
            if "Transfer-Encoding" not in headers:
                request.headers.pop("transfer-encoding", None)
            return await client.send(request)

    return asyncio.run(send())


@pytest.mark.parametrize(
    "framing,status",
    [
        ({"Content-Length": "5308417"}, 413),
        ({"Content-Length": "9" * 30}, 413),
        ({}, 411),
        ({"Content-Length": "bogus"}, 411),
        ({"Content-Length": "-1"}, 411),
        ({"Content-Length": "1", "Transfer-Encoding": "chunked"}, 411),
    ],
)
@pytest.mark.parametrize("public", [False, True])
def test_bad_framing_never_reads_or_parses(uploads, framing, status, public):
    app, _, headers, url = uploads
    if public:
        url = "/v1/public/tenants/framing/requisitions/unused/applications"

    def unread_body():
        raise AssertionError("Request body was read")
        yield b""

    with patch("starlette.requests.Request.form", side_effect=AssertionError("parsed")):
        response = send_stream(app, url, {**headers, **framing}, unread_body())
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    assert response.json()["type"].endswith(
        "#payload-too-large" if status == 413 else "#length-required"
    )


@pytest.mark.parametrize("actor", [None, "auditor", "outsider"])
def test_auth_precedes_any_body_read(uploads, actor):
    app, _, headers, url = uploads
    headers = {**headers, "X-Actor-Id": actor} if actor else {}

    def unread_body():
        raise AssertionError("Unauthorized request body was read")
        yield b""

    with patch("starlette.requests.Request.form", side_effect=AssertionError("parsed")):
        response = send_stream(app, url, {**headers, "Content-Length": "999999999"}, unread_body())
    assert response.status_code in (401, 403)
    assert response.headers["content-type"] == "application/problem+json"


@pytest.mark.parametrize("public", [False, True])
def test_understated_length_stops_at_body_cap_before_parsing(uploads, public):
    app, _, headers, url = uploads
    if public:
        url = "/v1/public/tenants/framing/requisitions/unused/applications"
    app.state.runtime_settings.attachment_max_bytes = 16

    def body():
        yield b"x" * 65552
        yield b"x"
        raise AssertionError("Read continued beyond the cap")

    with patch("starlette.requests.Request.form", side_effect=AssertionError("parsed")):
        response = send_stream(app, url, {**headers, "Content-Length": "1"}, body())
    assert response.status_code == 413
    assert response.json()["type"].endswith("#payload-too-large")


def test_staff_file_limit_and_multipart_validation(uploads, monkeypatch):
    from starlette.datastructures import UploadFile

    app, client, headers, url = uploads
    app.state.runtime_settings.attachment_max_bytes = 16
    original_read = UploadFile.read
    reads = []

    async def bounded_read(self, size=-1):
        reads.append(size)
        assert size == 17
        return await original_read(self, size)

    monkeypatch.setattr(UploadFile, "read", bounded_read)
    response = client.post(
        url,
        headers=headers,
        data={"document_type": "resume"},
        files={"file": ("cv.pdf", b"%PDF-" + b"x" * 11, "application/pdf")},
    )
    assert response.status_code == 201
    response = client.post(
        url,
        headers=headers,
        data={"document_type": "resume"},
        files={"file": ("cv.pdf", b"%PDF-" + b"x" * 12, "application/pdf")},
    )
    assert response.status_code == 413
    assert reads == [17, 17]


def test_malformed_multipart_returns_422(uploads):
    _, client, headers, url = uploads
    response = client.post(
        url, headers={**headers, "Content-Type": "multipart/form-data"}, content=b"bad form"
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    "data,files",
    [
        ({}, {"file": ("cv.pdf", b"%PDF-", "application/pdf")}),
        ({"document_type": "resume", "file": "not a file"}, {}),
        ({"document_type": ["resume", "other"]}, {"file": ("cv.pdf", b"%PDF-")}),
        ({"document_type": "resume"}, {"file": ("cv.pdf", b"%PDF-"), "extra": ("x", b"x")}),
    ],
)
def test_invalid_staff_form_is_422(uploads, data, files):
    _, client, headers, url = uploads
    assert client.post(url, headers=headers, data=data, files=files).status_code == 422


def test_staff_upload_openapi_keeps_multipart_contract(uploads):
    app, *_ = uploads
    operation = app.openapi()["paths"]["/v1/candidate-cases/{candidate_case_id}/attachments"][
        "post"
    ]
    schema = operation["requestBody"]["content"]["multipart/form-data"]["schema"]
    assert set(schema["required"]) == {"file", "document_type"}
    assert schema["properties"]["file"] == {"type": "string", "format": "binary"}
