"""Hub search through the API: the Add screen's search box (M2).

Driven through the test client against the scripted ``FakeHubClient``, which
records what the route asked for. The real mapping is covered in
``test_hub_client.py``; here the contract is the HTTP surface.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from hugging_raid.hub.contract import HubSearchResult, RateLimited
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import error_body, make_app


def _results() -> list[HubSearchResult]:
    return [
        HubSearchResult(
            repo_id="org/model",
            pipeline_tag="text-generation",
            library_name="transformers",
            downloads=1234,
            likes=56,
            gated="manual",
            last_modified="2024-09-25T17:00:57.000Z",
            created_at="2024-08-14T09:15:30.000Z",
            tags=["safetensors", "llama"],
            parameter_count=8030211248,
        ),
        HubSearchResult(repo_id="org/other", pipeline_tag=None, library_name=None),
    ]


def test_search_returns_models_with_the_payload_fields(tmp_path: Path) -> None:
    client = FakeHubClient(search_results=_results())
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        response = as_client.get("/api/hub/search", params={"q": "model", "limit": 1})

    assert response.status_code == 200
    assert response.json() == {
        "models": [
            {
                "repo_id": "org/model",
                "pipeline_tag": "text-generation",
                "library_name": "transformers",
                "downloads": 1234,
                "likes": 56,
                "gated": "manual",
                "last_modified": "2024-09-25T17:00:57.000Z",
                "created_at": "2024-08-14T09:15:30.000Z",
                "tags": ["safetensors", "llama"],
                "parameter_count": 8030211248,
            }
        ],
        "has_more": True,
    }
    assert client.search_log == [("model", 2)]


def test_the_default_limit_is_50(tmp_path: Path) -> None:
    client = FakeHubClient(search_results=_results())
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        response = as_client.get("/api/hub/search", params={"q": "model"})

    assert response.status_code == 200
    assert response.json()["has_more"] is False
    assert client.search_log == [("model", 51)]


def test_search_paginates_with_offset_and_reports_has_more(tmp_path: Path) -> None:
    client = FakeHubClient(search_results=_results())
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        first = as_client.get("/api/hub/search", params={"q": "model", "limit": 1, "offset": 0})
        second = as_client.get("/api/hub/search", params={"q": "model", "limit": 1, "offset": 1})
        bad_low = as_client.get("/api/hub/search", params={"q": "model", "offset": -1})
        bad_high = as_client.get("/api/hub/search", params={"q": "model", "offset": 501})

    assert first.status_code == 200
    assert [model["repo_id"] for model in first.json()["models"]] == ["org/model"]
    assert first.json()["has_more"] is True

    assert second.status_code == 200
    assert [model["repo_id"] for model in second.json()["models"]] == ["org/other"]
    assert second.json()["has_more"] is False
    assert client.search_log == [("model", 2), ("model", 3)]

    assert bad_low.status_code == 422
    assert bad_high.status_code == 422


def test_the_limit_cannot_exceed_50(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(search_results=_results()))

    with TestClient(app) as as_client:
        too_many = as_client.get("/api/hub/search", params={"q": "model", "limit": 51})
        too_few = as_client.get("/api/hub/search", params={"q": "model", "limit": 0})
        exact = as_client.get("/api/hub/search", params={"q": "model", "limit": 50})

    assert too_many.status_code == 422
    assert set(error_body(too_many)) == {"code", "message", "retryable"}
    assert too_few.status_code == 422
    assert exact.status_code == 200


def test_an_empty_or_blank_query_is_a_422_envelope(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(search_results=_results()))

    with TestClient(app) as as_client:
        for supplied in ("", "   "):
            response = as_client.get("/api/hub/search", params={"q": supplied})
            assert response.status_code == 422, supplied
            body = error_body(response)
            assert set(body) == {"code", "message", "retryable"}
            assert body["message"], supplied

        missing = as_client.get("/api/hub/search")

    assert missing.status_code == 422
    assert "error" in missing.json()


def test_a_hub_failure_is_the_envelope(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(search_error=RateLimited("slow down")))

    with TestClient(app) as as_client:
        response = as_client.get("/api/hub/search", params={"q": "model"})

    assert response.status_code == 502
    body = error_body(response)
    assert body["code"] == "bad_gateway"
    assert body["retryable"] is True
    assert "the Hub could not be reached" in body["message"]


def test_the_search_is_documented_in_the_openapi_schema(tmp_path: Path) -> None:
    app: FastAPI = make_app(tmp_path, FakeHubClient(search_results=_results()))
    spec = app.openapi()

    operation = spec["paths"]["/api/hub/search"]["get"]
    reference = operation["responses"]["200"]["content"]["application/json"]["schema"]["$ref"]
    assert reference == "#/components/schemas/SearchResponse"
    schemas = spec["components"]["schemas"]
    for name in ("SearchResponse", "HubSearchModel"):
        assert name in schemas
    properties = set(schemas["HubSearchModel"]["properties"])
    assert properties == {
        "repo_id",
        "pipeline_tag",
        "library_name",
        "downloads",
        "likes",
        "gated",
        "last_modified",
        "created_at",
        "tags",
        "parameter_count",
    }
