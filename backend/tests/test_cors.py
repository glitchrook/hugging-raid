"""No CORS: no Cross-Origin headers anywhere, not even for a preflight."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hugging_raid.main import create_app
from hugging_raid.settings import Settings

CORS_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-allow-credentials",
    "access-control-expose-headers",
    "access-control-max-age",
)


@pytest.fixture
def client(tmp_path: Path) -> TestClient:
    static_dir = tmp_path / "dist"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>x</html>", encoding="utf-8")
    return TestClient(create_app(Settings(static_dir=static_dir)), raise_server_exceptions=False)


def _assert_no_cors(response: Any) -> None:
    for name in CORS_HEADERS:
        assert name not in response.headers, name


def test_no_response_carries_a_cors_header(client: TestClient) -> None:
    for response in (
        client.get("/api/health"),
        client.get("/", headers={"Origin": "https://elsewhere.example"}),
        client.get("/no-such-route", headers={"Origin": "https://elsewhere.example"}),
        client.get("/assets/no-such.js", headers={"Origin": "https://elsewhere.example"}),
    ):
        _assert_no_cors(response)


def test_a_preflight_gets_no_cors_headers(client: TestClient) -> None:
    response = client.options(
        "/api/health",
        headers={
            "Origin": "https://elsewhere.example",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    _assert_no_cors(response)
    # A plain 405 naming the allowed method: no CORS middleware answered first.
    assert response.status_code == 405
    assert response.headers["allow"] == "GET"


def test_a_cross_origin_post_is_refused_without_cors_headers(client: TestClient) -> None:
    # M2: mutating requests must come from the UI's own origin. The check runs
    # before routing, so what used to be a 405 for this wrong-method POST is
    # now the same-origin refusal: 403, still with no CORS headers.
    response = client.post(
        "/api/health",
        headers={"Origin": "https://elsewhere.example", "Content-Type": "application/json"},
        json={},
    )

    _assert_no_cors(response)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
