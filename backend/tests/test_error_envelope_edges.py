"""More corners of the one error shape: custom HTTP errors, the catch-all, the schema.

The 404/405/422/500 basics live in test_error_envelope.py; this file covers what
that one does not: an HTTPException with a custom status, detail and headers, an
exception raised inside the frontend catch-all, HTML-hungry clients asking for
API paths, and what the OpenAPI schema promises about a 422.
"""

import logging
from pathlib import Path

import pytest
from fastapi import APIRouter
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException

import hugging_raid.frontend as frontend_module
from hugging_raid.errors import ErrorEnvelope
from hugging_raid.main import create_app
from hugging_raid.settings import Settings

INDEX_HTML = "<html>INDEX</html>"


def _dist(tmp_path: Path) -> Path:
    static_dir = tmp_path / "dist"
    static_dir.mkdir(exist_ok=True)
    (static_dir / "index.html").write_text(INDEX_HTML, encoding="utf-8")
    return static_dir


class _RecordCollector(logging.Handler):
    """Collect log records where a test can see them, emitting nothing."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def _router_with_corners() -> APIRouter:
    router = APIRouter()

    @router.get("/api/limited")
    async def limited() -> dict[str, bool]:
        raise HTTPException(status_code=429, detail="slow down", headers={"Retry-After": "30"})

    @router.get("/api/maintenance")
    async def maintenance() -> dict[str, bool]:
        raise HTTPException(status_code=503)

    return router


def test_an_http_exception_with_custom_status_detail_and_headers(tmp_path: Path) -> None:
    client = TestClient(
        create_app(Settings(static_dir=_dist(tmp_path)), extra_routers=[_router_with_corners()]),
        raise_server_exceptions=False,
    )

    response = client.get("/api/limited")

    assert response.status_code == 429
    assert response.headers["content-type"] == "application/json"
    assert response.headers["retry-after"] == "30"  # custom headers survive
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "too_many_requests"
    assert envelope.error.message == "slow down"
    assert envelope.error.retryable is False  # below the 500 floor


def test_an_http_exception_without_detail_uses_the_phrase_and_is_retryable(
    tmp_path: Path,
) -> None:
    client = TestClient(
        create_app(Settings(static_dir=_dist(tmp_path)), extra_routers=[_router_with_corners()]),
        raise_server_exceptions=False,
    )

    response = client.get("/api/maintenance")

    assert response.status_code == 503
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "service_unavailable"
    assert envelope.error.message == "Service Unavailable"
    assert envelope.error.retryable is True


def test_an_exception_inside_the_frontend_catch_all_is_a_json_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The catch-all is a route like any other: its crashes get the envelope too."""

    def exploding_response(*args: object, **kwargs: object) -> object:
        raise RuntimeError("secret from the catch-all")

    monkeypatch.setattr(frontend_module, "FileResponse", exploding_response)

    client = TestClient(
        create_app(Settings(static_dir=_dist(tmp_path))), raise_server_exceptions=False
    )
    # create_app leaves the root logger with the application's one handler, so
    # pytest's capture is gone by then: the traceback is collected with a
    # handler of the test's own, on the logger errors.py uses.
    collector = _RecordCollector()
    error_logger = logging.getLogger("hugging_raid.errors")
    error_logger.addHandler(collector)
    try:
        response = client.get("/")
    finally:
        error_logger.removeHandler(collector)

    assert response.status_code == 500
    assert response.headers["content-type"] == "application/json"
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "internal_server_error"
    assert envelope.error.retryable is True
    assert "secret" not in response.text  # no exception text in the body
    assert any(record.exc_info for record in collector.records)  # the traceback is in the log


def test_an_api_error_for_a_client_asking_for_html_is_still_json(tmp_path: Path) -> None:
    client = TestClient(
        create_app(Settings(static_dir=_dist(tmp_path))), raise_server_exceptions=False
    )

    response = client.get("/api/no-such-thing", headers={"Accept": "text/html"})

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    assert INDEX_HTML not in response.text


def test_the_schema_documents_the_422_the_api_really_answers(tmp_path: Path) -> None:
    # For a route with parameters, the 422 in the OpenAPI document must be the
    # ErrorEnvelope the application really answers: create_app includes every
    # router with ERROR_RESPONSES, so a client generated from the schema models
    # the body that is actually sent.
    router = APIRouter()

    @router.get("/api/echo")
    async def echo(count: int) -> dict[str, int]:
        return {"count": count}

    application = create_app(Settings(static_dir=_dist(tmp_path)), extra_routers=[router])
    documented = application.openapi()["paths"]["/api/echo"]["get"]["responses"]["422"]
    documented_ref = documented["content"]["application/json"]["schema"]["$ref"]
    answered = TestClient(application, raise_server_exceptions=False).get(
        "/api/echo", params={"count": "not-a-number"}
    )

    assert answered.status_code == 422
    ErrorEnvelope.model_validate(answered.json())  # this is the body in reality
    # The schema must promise the envelope the endpoint really returns.
    assert documented_ref == "#/components/schemas/ErrorEnvelope", (
        f"schema documents {documented_ref}, but the body is {answered.json()}"
    )
