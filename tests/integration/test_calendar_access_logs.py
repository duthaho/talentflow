import asyncio
import http.client
import logging
import socket
from urllib.parse import urlsplit

import pytest
import uvicorn
from fastapi.testclient import TestClient

from app.main import create_app
from tests.integration.test_interviewer_feedback import setup_interview_context


@pytest.mark.parametrize("http_protocol", ["h11", "httptools"])
@pytest.mark.parametrize("query", ["", "?download=1&q=private-search"])
def test_calendar_feed_token_is_redacted_from_access_logs(caplog, http_protocol, query):
    with TestClient(create_app("sqlite://")) as client:
        _, interviewer_headers, _ = setup_interview_context(client)
        subscription = client.post(
            "/v1/calendar-subscriptions", headers=interviewer_headers, json={}
        )
        assert subscription.status_code == 201
        feed_path = urlsplit(subscription.json()["feed_url"]).path
        token = feed_path.rsplit("/", 1)[-1].removesuffix(".ics")
        # TestClient does not emit Uvicorn access records. Exercise the real HTTP server.
        logger = logging.getLogger("uvicorn.access")
        with caplog.at_level(logging.INFO):
            caplog.clear()
            logger.addHandler(caplog.handler)  # Uvicorn normally disables propagation.
            try:
                status, body = asyncio.run(
                    _request_feed(client.app, feed_path + query, http_protocol)
                )
            finally:
                logger.removeHandler(caplog.handler)

    assert status == 200
    assert "BEGIN:VCALENDAR" in body
    access_records = [record for record in caplog.records if record.name == "uvicorn.access"]
    assert access_records  # Prevent a vacuous pass if access logging is disabled.
    assert any("/v1/calendar-feeds/{token}.ics" in record.getMessage() for record in access_records)
    for record in caplog.records:
        assert token not in record.getMessage()
        assert token not in str(record.args)
        assert "private-search" not in record.getMessage()
    if query:
        assert any("?download=1&q=REDACTED" in record.getMessage() for record in access_records)


async def _request_feed(app, target, http_protocol):
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        port = listener.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(
                app, http=http_protocol, log_config=None, lifespan="off", access_log=True
            )
        )
        task = asyncio.create_task(server.serve(sockets=[listener]))
        try:
            async with asyncio.timeout(10):
                while not server.started:
                    if task.done():
                        await task
                        raise AssertionError("Uvicorn stopped before becoming ready")
                    await asyncio.sleep(0.01)
                return await asyncio.to_thread(_get_feed, port, target)
        finally:
            server.should_exit = True
            await asyncio.wait_for(task, timeout=10)


def _get_feed(port, target):
    # Avoid HTTPX's client-side URL logging when capturing server/root records.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        connection.request("GET", target)
        response = connection.getresponse()
        return response.status, response.read().decode()
    finally:
        connection.close()
