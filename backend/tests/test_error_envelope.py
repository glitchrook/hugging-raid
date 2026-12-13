"""Every error the API returns has the one shape from AGENTS.md.

``{"error": {"code", "message", "retryable"}}``, as ``application/json``.
Each test validates the body against the ``ErrorEnvelope`` model, so the
shape is not just asserted by hand.
"""

import logging

from fastapi import APIRouter
from fastapi.testclient import TestClient

from hugging_raid.errors import ErrorEnvelope
from hugging_raid.main import create_app


class _RecordCollector(logging.Handler):
    """Collect log records where a test can see them, emitting nothing."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _router_with_test_endpoints() -> APIRouter:
    """Endpoints a future milestone could add, for the 422 and 500 paths.

    They must arrive through ``create_app``: the frontend catch-all claims
    every path, so routes registered after ``create_app`` are unreachable.
    """
    router = APIRouter()

    @router.get("/api/echo")
    async def echo(count: int) -> dict[str, int]:
        return {"count": count}

    @router.get("/api/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError("secret failure detail")

    return router


def test_an_unknown_api_route_answers_the_envelope() -> None:
    client = TestClient(create_app())

    response = client.get("/api/no-such-thing")

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "not_found"
    assert envelope.error.message
    assert envelope.error.retryable is False


def test_a_wrong_method_answers_the_envelope_with_allow() -> None:
    client = TestClient(create_app())

    response = client.delete("/api/health")

    assert response.status_code == 405
    assert response.headers["content-type"] == "application/json"
    assert "GET" in response.headers["allow"]
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "method_not_allowed"
    assert envelope.error.retryable is False


def test_a_failing_validation_answers_the_envelope() -> None:
    application = create_app(extra_routers=[_router_with_test_endpoints()])
    client = TestClient(application)

    response = client.get("/api/echo", params={"count": "not-a-number"})

    assert response.status_code == 422
    assert response.headers["content-type"] == "application/json"
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "unprocessable_entity"
    assert envelope.error.retryable is False


def test_an_unhandled_exception_answers_a_generic_envelope_and_logs_the_traceback() -> None:
    application = create_app(extra_routers=[_router_with_test_endpoints()])
    client = TestClient(application, raise_server_exceptions=False)
    # create_app leaves the root logger with the application's one handler, so
    # pytest's capture is gone by then: the traceback is collected with a
    # handler of the test's own, on the logger errors.py uses.
    collector = _RecordCollector()
    error_logger = logging.getLogger("hugging_raid.errors")
    error_logger.addHandler(collector)
    try:
        response = client.get("/api/boom")
    finally:
        error_logger.removeHandler(collector)

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    # Generic message: no exception text and no traceback in the response.
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "internal_server_error"
    assert envelope.error.message == "Internal server error."
    assert envelope.error.retryable is True
    assert "secret" not in response.text
    # The traceback went to the log instead.
    assert any(record.exc_info for record in collector.records)


def test_no_response_has_a_cors_header() -> None:
    client = TestClient(create_app())

    for response in (client.get("/api/health"), client.get("/api/no-such-thing")):
        assert "access-control-allow-origin" not in response.headers
