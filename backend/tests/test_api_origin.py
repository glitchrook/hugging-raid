"""Mutating API requests must come from the UI's own origin (M2).

One middleware in ``main.py`` compares the ``Origin`` header's host and port
with the request's ``Host`` header. A request without ``Origin`` passes, and
GET and HEAD are never checked; no CORS header is ever added, because no
cross-origin request is ever allowed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from hugging_raid.errors import ErrorEnvelope
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import make_app

FILE_A, FILE_B = "model-00001.safetensors", "model-00002.safetensors"
TWO_FILES = {FILE_A: b"a" * 40, FILE_B: b"b" * 40}


def _post_prepare(client: TestClient, headers: dict[str, str]) -> Any:
    return client.post("/api/models/prepare", json={"input": "org/model"}, headers=headers)


def test_a_same_origin_mutation_passes(tmp_path: Path) -> None:
    # The test client's Host header is ``testserver``.
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as client:
        response = _post_prepare(client, {"Origin": "http://testserver"})

    assert response.status_code == 200
    assert response.json()["repo_id"] == "org/model"


def test_the_vite_dev_proxy_shape_passes(tmp_path: Path) -> None:
    # `make dev`: Vite on :5173 proxies /api to :8000 without rewriting Host.
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as client:
        response = _post_prepare(
            client, {"Host": "localhost:5173", "Origin": "http://localhost:5173"}
        )

    assert response.status_code == 200


def test_a_cross_origin_mutation_is_the_403_envelope(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as client:
        response = _post_prepare(client, {"Origin": "https://elsewhere.example"})

    assert response.status_code == 403
    envelope = ErrorEnvelope.model_validate(response.json())
    assert envelope.error.code == "forbidden"
    assert envelope.error.retryable is False
    assert "own origin" in envelope.error.message
    assert "access-control-allow-origin" not in response.headers


def test_origin_null_is_refused(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as client:
        response = _post_prepare(client, {"Origin": "null"})

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def test_a_port_mismatch_is_refused_even_on_the_same_host(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as client:
        response = _post_prepare(
            client, {"Host": "localhost:5173", "Origin": "http://localhost:8000"}
        )

    assert response.status_code == 403


def test_a_request_without_an_origin_passes(tmp_path: Path) -> None:
    # curl, the tests, the owner's smoke run.
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as client:
        response = _post_prepare(client, {})

    assert response.status_code == 200


def test_every_mutating_method_is_checked(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
    headers = {"Origin": "https://elsewhere.example"}

    with TestClient(app) as client:
        put = client.put("/api/models/nope/edits", json={"license": "mit"}, headers=headers)
        patch = client.patch("/api/models", json={}, headers=headers)
        delete = client.delete("/api/models/nope", headers=headers)

    assert put.status_code == 403
    assert patch.status_code == 403
    assert delete.status_code == 403


def test_get_and_head_are_never_checked(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
    headers = {"Origin": "https://elsewhere.example"}

    with TestClient(app) as client:
        get = client.get("/api/models", headers=headers)
        head = client.head("/api/health", headers=headers)

    assert get.status_code == 200
    assert head.status_code == 200
    assert head.content == b""
