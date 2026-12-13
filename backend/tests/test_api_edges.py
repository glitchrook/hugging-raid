"""The library API's corner cases: unsafe names, every input form, envelopes.

Driven through the test client against fake Hub clients, like
``test_api_models``. Where a test names a defect in a comment, it is the repro
for the fix agent: the assertion states the decided behaviour.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from hugging_raid.archive.manifest import HubBlock, manifest_path
from hugging_raid.hub.contract import AccessDenied
from hugging_raid.jobs.state import new_job_state, write_job_state
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import error_body, make_app, wait_until
from tests.test_scanner import complete_model, make_manifest

FILE_A, FILE_B = "model-00001.safetensors", "model-00002.safetensors"
TWO_FILES = {FILE_A: b"a" * 40, FILE_B: b"b" * 40}

CORS_HEADERS = (
    "access-control-allow-origin",
    "access-control-allow-methods",
    "access-control-allow-headers",
    "access-control-allow-credentials",
    "access-control-expose-headers",
    "access-control-max-age",
)


def _failed_state(config: Path, repo_id: str = "org/model") -> None:
    """A persisted failed job state for *repo_id*."""
    state = new_job_state(
        repo_id=repo_id,
        requested_revision="main",
        revision="3" * 40,
        upstream=[],
        hub=HubBlock(),
    )
    state.status = "failed"
    state.error = "downloading failed"
    write_job_state(config, state)


# -- (g) unsafe directory names and junk under the archive root ------------------


class TestUnsafeDirNames:
    def test_dot_and_slash_names_are_404_envelopes_never_paths(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root = tmp_path / "models"
        root.mkdir(parents=True)
        (root / ".cache" / "junk").mkdir(parents=True)

        with TestClient(app) as client:
            for name in ("/api/models/.cache", "/api/models/%2E%2E", "/api/models/%2ecache"):
                response = client.get(name)
                assert response.status_code == 404, name
                assert response.headers["content-type"].startswith("application/json")
                assert set(response.json()["error"]) == {"code", "message", "retryable"}

    def test_an_encoded_slash_in_the_name_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as client:
            response = client.get("/api/models/org--model%2Fextra")

        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/json")
        assert set(response.json()["error"]) == {"code", "message", "retryable"}

    def test_a_dot_directory_with_a_manifest_inside_is_invisible(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root = tmp_path / "models"
        hidden = root / ".cache" / "org--model"
        hidden.mkdir(parents=True)
        (hidden / "model.bin").write_bytes(b"0" * 10)
        (hidden / manifest_path(hidden).name).write_text(
            make_manifest().model_dump_json(), encoding="utf-8"
        )

        with TestClient(app) as client:
            listing = client.get("/api/models").json()

        assert listing["models"] == []
        assert listing["skipped"] == []


class TestListingClassification:
    def test_every_kind_of_junk_is_classified_and_none_crashes_the_scan(
        self, tmp_path: Path
    ) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root = tmp_path / "models"
        root.mkdir(parents=True)
        complete_model(root, make_manifest())
        (root / ".hidden").mkdir()
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        (root / "linked--model").symlink_to(elsewhere)
        (root / "notes.txt").write_text("not a model", encoding="utf-8")
        bad_json = root / "bad--json"
        bad_json.mkdir()
        (bad_json / manifest_path(bad_json).name).write_bytes(b"\x00\x01 not json")
        truncated = root / "trunc--ated"
        truncated.mkdir()
        (truncated / manifest_path(truncated).name).write_text(
            make_manifest().model_dump_json()[:30], encoding="utf-8"
        )

        with TestClient(app) as client:
            response = client.get("/api/models")

        assert response.status_code == 200
        listed = {model["dir_name"]: model["state"] for model in response.json()["models"]}
        assert listed == {
            "org--model": "complete",
            "bad--json": "incomplete",
            "trunc--ated": "incomplete",
        }
        assert response.json()["skipped"] == ["linked--model"]


# -- (h) prepare: every input form, and nothing ever touches the disk -------------


class TestPrepareInputForms:
    def test_each_accepted_form_resolves_to_the_same_repository(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES, sha="7" * 40)
        app = make_app(tmp_path, client)
        accepted = [
            "org/model",
            "https://huggingface.co/org/model",
            "https://huggingface.co/org/model/tree/main",
            "hf://org/model",
            "hf:///org/model",
        ]

        with TestClient(app) as c:
            for supplied in accepted:
                response = c.post("/api/models/prepare", json={"input": supplied})
                assert response.status_code == 200, supplied
                assert response.json()["repo_id"] == "org/model"
                assert response.json()["revision"] == "7" * 40

        assert not (tmp_path / "models").exists(), "prepare never creates a model directory"
        assert not (tmp_path / "config" / "jobs").exists(), "prepare never creates job state"

    def test_the_revision_of_a_tree_url_reaches_the_hub_call(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post(
                "/api/models/prepare",
                json={"input": "https://huggingface.co/org/model/tree/v1.0"},
            )

        assert response.status_code == 200
        assert client.describe_log == [("org/model", "v1.0")]

    @classmethod
    def _rejected(cls, c: TestClient, supplied: str) -> None:
        response = c.post("/api/models/prepare", json={"input": supplied})
        assert response.status_code == 422, supplied
        body = error_body(response)
        assert set(body) == {"code", "message", "retryable"}
        assert body["message"], "the message says what to paste instead"

    def test_each_malformed_form_is_a_422_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            for supplied in (
                "",
                "   ",
                "org/model/extra",
                "https://example.com/org/model",
                "ftp://huggingface.co/org/model",
                "hf://org/model/config.json",
                "just-a-name",
            ):
                self._rejected(c, supplied)

        assert not (tmp_path / "models").exists()
        assert not (tmp_path / "config" / "jobs").exists()


# -- (i) job status: repo ids with slashes, invalid ids, trailing slashes ----------


class TestJobStatusEdges:
    def test_a_repo_id_with_a_slash_answers_200(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        _failed_state(tmp_path / "config")

        with TestClient(app) as c:
            response = c.get("/api/jobs/org/model")

        assert response.status_code == 200
        assert response.json()["repo_id"] == "org/model"
        assert response.json()["status"] == "failed"

    def test_invalid_and_unknown_ids_are_404_envelopes(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            for supplied in ("noslash", "a/b/c", "org/gone"):
                response = c.get(f"/api/jobs/{supplied}")
                assert response.status_code == 404, supplied
                assert response.headers["content-type"].startswith("application/json")
                assert set(response.json()["error"]) == {"code", "message", "retryable"}

    def test_a_trailing_slash_is_a_json_404_not_html(self, tmp_path: Path) -> None:
        # "org/model/" is not a repository id; the observed behaviour today is a
        # 404 envelope with a message naming it, which is the acceptable answer.
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        _failed_state(tmp_path / "config")

        with TestClient(app) as c:
            response = c.get("/api/jobs/org/model/")

        assert response.status_code == 404
        assert response.headers["content-type"].startswith("application/json")
        assert set(response.json()["error"]) == {"code", "message", "retryable"}
        assert not response.text.lstrip().startswith("<")


# -- (j) delete ------------------------------------------------------------------


class TestDeleteEdges:
    def test_delete_removes_the_entry_and_the_listing_forgets_it(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root, config = tmp_path / "models", tmp_path / "config"
        (root / "org--model").mkdir(parents=True)
        (root / "org--model" / FILE_A).write_bytes(b"a" * 5)
        state = new_job_state(
            repo_id="org/model",
            requested_revision="main",
            revision="3" * 40,
            upstream=[],
            hub=HubBlock(),
        )
        state.status = "cancelled"
        write_job_state(config, state)

        with TestClient(app) as c:
            assert c.get("/api/models").json()["models"] != []
            response = c.delete("/api/models/org--model")
            assert response.status_code == 200
            assert c.get("/api/models").json()["models"] == []
            assert c.delete("/api/models/.cache").status_code == 404
            assert c.delete("/api/models/%2E%2E").status_code == 404

        assert not (root / "org--model").exists()
        assert not (config / "jobs" / "org--model.json").exists()


# -- (k) the envelope is the only error shape, and there is no CORS ---------------


class TestErrorShapeEverywhere:
    def test_every_error_status_is_the_json_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        cases: list[tuple[str, str, Any, int]] = [
            ("put", "/api/models", None, 405),
            ("delete", "/api/health", None, 405),
            ("get", "/api/no-such-endpoint", None, 404),
            ("post", "/api/models", {"json": {}}, 422),
            ("post", "/api/models/prepare", {"json": {"input": ""}}, 422),
        ]

        with TestClient(app) as c:
            for method, url, extra, expected in cases:
                response = getattr(c, method)(url, **(extra or {}))
                assert response.status_code == expected, f"{method} {url}"
                assert response.headers["content-type"].startswith("application/json")
                body = response.json()["error"]
                assert set(body) == {"code", "message", "retryable"}
                assert isinstance(body["retryable"], bool)
                assert not response.text.lstrip().startswith("<")
                for header in CORS_HEADERS:
                    assert header not in response.headers

    def test_a_success_answers_without_cors_headers_either(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            response = c.get("/api/models", headers={"Origin": "https://elsewhere.example"})

        assert response.status_code == 200
        for header in CORS_HEADERS:
            assert header not in response.headers


# -- (l) the OpenAPI document ------------------------------------------------------


class TestOpenApi:
    def test_the_m1_endpoints_are_documented_with_their_pydantic_models(
        self, tmp_path: Path
    ) -> None:
        app: FastAPI = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        spec = app.openapi()
        paths = spec["paths"]
        schemas = spec["components"]["schemas"]

        assert "/api/models" in paths
        models_get = paths["/api/models"]["get"]["responses"]["200"]
        assert (
            models_get["content"]["application/json"]["schema"]["$ref"]
            == "#/components/schemas/ModelsResponse"
        )
        created = paths["/api/models"]["post"]
        assert (
            created["responses"]["202"]["content"]["application/json"]["schema"]["$ref"]
            == "#/components/schemas/StartResponse"
        )
        assert (
            created["responses"]["422"]["content"]["application/json"]["schema"]["$ref"]
            == "#/components/schemas/ErrorEnvelope"
        )
        assert (
            paths["/api/jobs/{repo_id}"]["get"]["responses"]["200"]["content"]["application/json"][
                "schema"
            ]["$ref"]
            == "#/components/schemas/JobView"
        )
        assert (
            paths["/api/models/{dir_name}"]["get"]["responses"]["200"]["content"][
                "application/json"
            ]["schema"]["$ref"]
            == "#/components/schemas/ModelDetail"
        )
        for name in ("ModelsResponse", "StartResponse", "JobView", "ModelDetail", "ErrorEnvelope"):
            assert name in schemas


# -- D2: an empty selection is refused --------------------------------------------


def test_an_empty_selection_is_refused_and_creates_nothing(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    with TestClient(app) as c:
        response = c.post("/api/models", json={"repo_id": "org/model", "selected_files": []})

    assert response.status_code == 422
    assert "no files were selected" in error_body(response)["message"]
    assert not (tmp_path / "models").exists(), "nothing is created"
    assert not (tmp_path / "config" / "jobs").exists()


# -- D3: no secret ever reaches an API response -----------------------------------


def test_a_hub_error_message_never_carries_a_token_into_an_api_body(tmp_path: Path) -> None:
    # AGENTS.md rule 5: the worker redacts error text where it persists it, so
    # a token the Hub echoed in a message never comes back out through
    # GET /api/jobs/... or GET /api/models/....
    token = "hf_" + "1a2b3c4d5e6f" * 3  # token-shaped, fake, no underscore inside
    poisoned = AccessDenied(f"the Hub rejected the token {token} for org/model")
    client = FakeHubClient(files=TWO_FILES, download_failures={FILE_A: [poisoned]})
    app = make_app(tmp_path, client)

    with TestClient(app) as c:
        c.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: c.get("/api/jobs/org/model").json().get("status") == "failed")
        for body in (
            c.get("/api/jobs/org/model").text,
            c.get("/api/models/org--model").text,
        ):
            assert token not in body
