"""Edges of GET /api/health: methods, query strings, trailing slashes, the schema."""

import pytest
from fastapi.testclient import TestClient

from hugging_raid.errors import ErrorEnvelope
from hugging_raid.main import app

client = TestClient(app, raise_server_exceptions=False)


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE", "OPTIONS"])
def test_other_methods_answer_the_envelope_with_allow(method: str) -> None:
    response = client.request(method, "/api/health")

    assert response.status_code == 405
    assert response.headers["content-type"] == "application/json"
    assert response.headers["allow"] == "GET"
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "method_not_allowed"
    assert envelope.error.retryable is False


# RFC 9110, section 9.3.2: every GET route under /api/ also answers HEAD, with
# the GET status and headers and no body, so a HEAD liveness probe on the one
# documented endpoint works.
def test_head_answers_like_get_without_a_body() -> None:
    response = client.head("/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.content == b""


def test_a_query_string_is_ignored() -> None:
    response = client.get("/api/health", params={"whatever": "1", "more": "x"})

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_a_trailing_slash_never_answers_html() -> None:
    # The catch-all claims /api/health/ before any redirect could happen, and
    # refuses the api/ prefix: the answer is the JSON envelope, never HTML.
    response = client.get("/api/health/", headers={"Accept": "text/html"})

    assert response.status_code == 404
    assert response.headers["content-type"] == "application/json"
    ErrorEnvelope.model_validate(response.json())
    assert "text/html" not in response.headers.get("content-type", "")


def test_the_500_is_documented_with_the_envelope_in_the_schema() -> None:
    operation = app.openapi()["paths"]["/api/health"]["get"]

    assert operation["responses"]["500"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ErrorEnvelope"
    }


def test_every_documented_path_is_under_the_api_prefix() -> None:
    # M0 held the schema to GET-only ("nothing changes state"); M1's archive
    # routes add POST and DELETE, and the editable details add PUT, on purpose.
    # What still holds: every documented path is JSON under /api/, and the
    # frontend catch-all never documents.
    paths = app.openapi()["paths"]

    assert paths, "the schema is empty"
    for path, operations in paths.items():
        assert path.startswith("/api/"), path
        for method in operations:
            assert method in ("get", "post", "put", "delete"), f"{path} documents {method}"
