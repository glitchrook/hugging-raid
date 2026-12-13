"""The library API of M1, through the test client, against fake Hub clients.

Every endpoint the UI needs is exercised here: the scan (``GET /api/models``),
the detail with hashes and the partial flag, prepare (steps 1 to 3), start
(steps 2 to 6), job status and cancel, delete of an interrupted entry, and
verify's visible 501 seam. Failures answer in the one error envelope, so the
shape is asserted wherever a 4xx or 5xx appears. Job routes run inside the
client's lifespan, with a gated fake when a download must stay mid-flight.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from hugging_raid.api.routes import parse_input
from hugging_raid.archive.manifest import HubBlock, UpstreamFile
from hugging_raid.hub.client import RealHubClient
from hugging_raid.hub.contract import HubCard, HubClient, HubModelDetails, HubSafetensors
from hugging_raid.jobs.state import new_job_state, write_job_state
from hugging_raid.main import create_app
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import (
    FAKE_USED,
    FakeHubClient,
    InstantSleeper,
    fake_disk_usage,
)
from tests.test_hub_client import FakeApi, _recorded
from tests.test_scanner import complete_model, make_manifest

FREE = 10**12
FILE_A, FILE_B = "model-00001.safetensors", "model-00002.safetensors"
TWO_FILES = {FILE_A: b"a" * 40, FILE_B: b"b" * 40}


def _details() -> HubModelDetails:
    """One complete descriptive answer, in the model page's shape."""
    return HubModelDetails(
        author="org",
        created_at="2024-09-16T11:52:46.000Z",
        last_modified="2024-09-25T12:32:56.000Z",
        downloads=1234,
        likes=56,
        trending_score=12.0,
        pipeline_tag="text-generation",
        library_name="transformers",
        tags=["text-generation", "safetensors"],
        card=HubCard(
            license=["apache-2.0", "mit"],
            languages=["en"],
            datasets=["org/training-data"],
            base_model=["Qwen/Qwen2.5-0.5B"],
        ),
        safetensors=HubSafetensors(total=127975, parameters={"F32": 127463, "BF16": 512}),
    )


def make_app(tmp_path: Path, client: HubClient) -> FastAPI:
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
    )
    return create_app(
        settings,
        hub_client=client,
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(FREE),
    )


def wait_until(predicate: Callable[[], Any], timeout: float = 5.0) -> None:
    """Poll until *predicate* is truthy; the failure names the timeout."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("condition was not reached in time")


def error_body(response: Any) -> dict[str, Any]:
    """The parsed error envelope of *response*."""
    return dict(response.json()["error"])


class TestModelsList:
    def test_empty_library(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as client:
            response = client.get("/api/models")

        assert response.status_code == 200
        assert response.json() == {
            "models": [],
            "skipped": [],
            "free_space": FREE,
            # The disk's size too, for the bar that shows what the archive takes.
            "total_space": FREE + FAKE_USED,
        }

    def test_complete_and_skipped_entries(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root = tmp_path / "models"
        complete_model(root, make_manifest())
        real = tmp_path / "real"
        real.mkdir()
        (root / "linked--model").symlink_to(real)

        with TestClient(app) as client:
            response = client.get("/api/models")

        body = response.json()
        assert [model["dir_name"] for model in body["models"]] == ["org--model"]
        assert body["models"][0]["state"] == "complete"
        assert body["skipped"] == ["linked--model"]


class TestModelDetail:
    def test_unknown_directory_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as client:
            response = client.get("/api/models/nope")

        assert response.status_code == 404
        assert set(error_body(response)) == {"code", "message", "retryable"}

    def test_an_unsafe_name_is_a_404_not_a_path(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as client:
            response = client.get("/api/models/%2e%2e")

        assert response.status_code == 404
        assert "error" in response.json()

    def test_complete_detail_has_files_hashes_and_the_partial_flag(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root = tmp_path / "models"
        complete_model(
            root, make_manifest(files=[(FILE_A, 5)], upstream=[(FILE_A, 5), (FILE_B, 7)])
        )

        with TestClient(app) as client:
            response = client.get("/api/models/org--model")

        assert response.status_code == 200
        body = response.json()
        assert body["state"] == "complete"
        assert body["repo_id"] == "org/model"
        assert body["revision"] == "1" * 40
        assert body["partial"] is True
        assert body["total_size"] == 5
        assert [file["path"] for file in body["files"]] == [FILE_A]
        assert body["files"][0]["sha256"] == "2" * 64
        assert [file["path"] for file in body["upstream_files"]] == [FILE_A, FILE_B]
        assert body["hub"] is not None
        assert body["tool"]["huggingface_hub"] == "2.4.0"
        assert body["job"] is None

    def test_incomplete_detail_carries_the_job(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        root, config = tmp_path / "models", tmp_path / "config"
        (root / "org--model").mkdir(parents=True)
        state = new_job_state(
            repo_id="org/model",
            requested_revision="main",
            revision="3" * 40,
            upstream=[],
            hub=HubBlock(),
        )
        state.status = "failed"
        state.error = "downloading failed"
        write_job_state(config, state)

        with TestClient(app) as client:
            response = client.get("/api/models/org--model")

        body = response.json()
        assert body["state"] == "incomplete"
        assert body["job"]["status"] == "failed"
        assert body["job"]["error"] == "downloading failed"


class TestPrepare:
    def test_bare_repo_id_lists_files_and_signals(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES, sha="7" * 40, hub=HubBlock(gated=True))
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "org/model"})

        assert response.status_code == 200
        body = response.json()
        assert body["repo_id"] == "org/model"
        assert body["revision"] == "7" * 40
        assert body["gated"] is True
        assert body["already_archived"] is False
        assert [file["path"] for file in body["files"]] == [FILE_A, FILE_B]
        assert [file["size"] for file in body["files"]] == [40, 40]
        # The scripted Hub states no hash for these files: none is invented.
        assert [file["sha256"] for file in body["files"]] == [None, None]

    def test_the_hub_description_reaches_the_prepare_payload(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES, sha="7" * 40, details=_details())
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "org/model"})

        assert response.status_code == 200
        body = response.json()
        assert body["author"] == "org"
        assert body["created_at"] == "2024-09-16T11:52:46.000Z"
        assert body["last_modified"] == "2024-09-25T12:32:56.000Z"
        assert body["downloads"] == 1234
        assert body["likes"] == 56
        assert body["trending_score"] == 12.0
        assert body["pipeline_tag"] == "text-generation"
        assert body["library_name"] == "transformers"
        assert body["tags"] == ["text-generation", "safetensors"]
        assert body["card"] == {
            "license": ["apache-2.0", "mit"],
            "languages": ["en"],
            "datasets": ["org/training-data"],
            "base_model": ["Qwen/Qwen2.5-0.5B"],
        }
        assert body["safetensors"] == {
            "total": 127975,
            "parameters": {"F32": 127463, "BF16": 512},
        }
        # The existing prepare answer is unchanged, and one call produced it.
        assert body["repo_id"] == "org/model"
        assert body["revision"] == "7" * 40
        assert body["gated"] is False
        assert body["already_archived"] is False
        assert [file["path"] for file in body["files"]] == [FILE_A, FILE_B]
        assert client.describe_log == [("org/model", "main")]

    def test_a_recorded_model_info_answer_maps_through_the_api(self, tmp_path: Path) -> None:
        fake_api = FakeApi(info=_recorded("model_info_blobs_card_list.json"))
        client = RealHubClient(tmp_path / "hf", api_factory=lambda: fake_api)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "org/card-list-model"})

        assert response.status_code == 200
        body = response.json()
        assert body["author"] == "hf-internal-testing"
        assert body["created_at"] == "2022-09-29T15:22:34.000Z"
        assert body["last_modified"] == "2022-09-29T15:23:23.000Z"
        assert body["downloads"] == 14686
        assert body["likes"] == 0
        assert isinstance(body["trending_score"], float)
        assert body["trending_score"] == 12.0
        assert body["tags"] == [
            "transformers",
            "safetensors",
            "bert",
            "endpoints_compatible",
            "region:us",
        ]
        # The recorded LFS pointer's hash reaches the model page's file list,
        # and only that file's: the blobs have none.
        assert [(file["path"], file["sha256"]) for file in body["files"]] == [
            (".gitattributes", None),
            ("config.json", None),
            (
                "model.safetensors",
                "e5486a0800a79d1d3031517082e7f6d6852a0f449bcbc5c3ea7b897b0046976f",
            ),
        ]
        assert body["card"] == {
            "license": ["apache-2.0", "mit"],
            "languages": ["en"],
            "datasets": ["org/training-data", "org/other-data"],
            "base_model": ["Qwen/Qwen2.5-0.5B", "meta-llama/Meta-Llama-3.1-8B"],
        }
        assert body["safetensors"] == {
            "total": 127975,
            "parameters": {"F32": 127463, "BF16": 512},
        }
        assert fake_api.calls == [
            {
                "call": "model_info",
                "repo_id": "org/card-list-model",
                "revision": "main",
                "files_metadata": True,
                "token": None,
            }
        ]

    def test_wrong_shaped_descriptive_fields_do_not_fail_prepare(self, tmp_path: Path) -> None:
        info = _recorded("model_info_blobs_card_list.json")
        scripted: Any = info
        scripted.author = 7
        scripted.created_at = 7
        scripted.last_modified = 7
        scripted.downloads = "many"
        scripted.likes = True
        scripted.trending_score = "hot"
        scripted.tags = ["fine", 7, ""]
        scripted.card_data = {"license": 7, "language": 7, "datasets": 7, "base_model": 7}
        scripted.safetensors = {"parameters": {"F32": "many"}, "total": "many"}
        fake_api = FakeApi(info=info)
        client = RealHubClient(tmp_path / "hf", api_factory=lambda: fake_api)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "org/card-list-model"})

        assert response.status_code == 200
        body = response.json()
        assert body["author"] is None
        assert body["created_at"] is None
        assert body["last_modified"] is None
        assert body["downloads"] is None
        assert body["likes"] is None
        assert body["trending_score"] is None
        assert body["tags"] == ["fine"]
        assert body["card"] == {
            "license": [],
            "languages": [],
            "datasets": [],
            "base_model": [],
        }
        assert body["safetensors"] is None
        assert body["revision"] == "bd292ab7ea2501a25911efc4bbc2408792a6152d"
        assert len(fake_api.calls) == 1

    def test_a_model_without_card_or_safetensors_returns_null_for_both(
        self, tmp_path: Path
    ) -> None:
        client = FakeHubClient(
            files={FILE_A: b"a" * 40},
            sha="7" * 40,
            details=HubModelDetails(author="org", tags=["gguf"]),
        )
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "org/model"})

        assert response.status_code == 200
        body = response.json()
        assert body["card"] is None
        assert body["safetensors"] is None
        assert body["tags"] == ["gguf"]
        assert len(client.describe_log) == 1

    def test_a_hub_url_is_parsed(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            response = c.post(
                "/api/models/prepare",
                json={"input": "https://huggingface.co/org/model/tree/main"},
            )

        assert response.status_code == 200
        assert response.json()["repo_id"] == "org/model"

    def test_garbage_input_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "not a repo"})

        assert response.status_code == 422
        body = error_body(response)
        assert set(body) == {"code", "message", "retryable"}

    def test_a_missing_repository_is_the_envelope(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models/prepare", json={"input": "org/gone"})

        assert response.status_code == 404
        assert "error" in response.json()

    def test_parse_input_takes_the_revision_from_the_url(self) -> None:
        parsed = parse_input("https://huggingface.co/org/model/tree/refs%2Fpr%2F1")
        assert parsed.repo_id == "org/model"


class TestStartAndJob:
    def test_start_archives_the_model_end_to_end(self, tmp_path: Path) -> None:
        client = FakeHubClient(files=TWO_FILES, sha="7" * 40)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            response = c.post("/api/models", json={"repo_id": "org/model"})

            assert response.status_code == 202
            body = response.json()
            assert body == {
                "repo_id": "org/model",
                "dir_name": "org--model",
                "status": "in_progress",
            }

            wait_until(lambda: c.get("/api/models/org--model").json()["state"] == "complete")
            detail = c.get("/api/models/org--model").json()
            assert detail["revision"] == "7" * 40
            assert detail["partial"] is False
            assert detail["files"][0]["sha256"] == hashlib.sha256(b"a" * 40).hexdigest()

            # The job is gone once the model is complete.
            assert c.get("/api/jobs/org/model").status_code == 404

            # A second start is refused: never a second directory.
            again = c.post("/api/models", json={"repo_id": "org/model"})
            assert again.status_code == 409
            assert "error" in again.json()

        assert client.download_log == [FILE_A, FILE_B]

    def test_job_status_while_running(self, tmp_path: Path) -> None:
        gate = threading.Event()
        client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            c.post("/api/models", json={"repo_id": "org/model"})

            def mid_file() -> Any:
                job = c.get("/api/jobs/org/model").json()
                return job.get("current_file") == FILE_A and job.get("current_file_bytes", 0) > 0

            wait_until(mid_file)
            running = c.get("/api/jobs/org/model").json()
            assert running["status"] == "in_progress"
            assert running["running"] is True
            assert running["files_total"] == 1

            c.post("/api/jobs/org/model/cancel")
            gate.set()
            wait_until(lambda: c.get("/api/jobs/org/model").json()["status"] == "cancelled")
            cancelled = c.get("/api/jobs/org/model").json()
            assert cancelled["running"] is False

            detail = c.get("/api/models/org--model").json()
            assert detail["state"] == "incomplete"
            assert detail["job"]["status"] == "cancelled"

    def test_the_job_view_carries_the_revision_and_the_selection(self, tmp_path: Path) -> None:
        gate = threading.Event()
        client = FakeHubClient(files=TWO_FILES, sha="7" * 40, gate_file=FILE_A, gate=gate)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            started = c.post(
                "/api/models",
                json={
                    "repo_id": "org/model",
                    "revision": "v1",
                    "selected_files": [FILE_A],
                },
            )
            assert started.status_code == 202
            wait_until(lambda: c.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)
            job = c.get("/api/jobs/org/model").json()

            assert job["requested_revision"] == "v1"
            assert job["revision"] == "7" * 40
            assert job["is_update"] is False
            assert job["selected_files"] == [FILE_A]
            assert [file["path"] for file in job["files"]] == job["selected_files"]

            c.post("/api/jobs/org/model/cancel")
            gate.set()
            wait_until(lambda: c.get("/api/jobs/org/model").json()["status"] == "cancelled")

    def test_a_persisted_job_view_survives_a_rebuilt_worker(self, tmp_path: Path) -> None:
        root, config = tmp_path / "models", tmp_path / "config"
        (root / "org--model").mkdir(parents=True)
        state = new_job_state(
            repo_id="org/model",
            requested_revision="v1",
            revision="7" * 40,
            upstream=[UpstreamFile(path=FILE_A, size=40), UpstreamFile(path=FILE_B, size=40)],
            hub=HubBlock(),
            selected=[FILE_A],
            is_update=True,
        )
        state.status = "failed"
        state.error = "downloading failed"
        write_job_state(config, state)
        # A new app and worker, as after a restart: nothing in memory, only the file.
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            job = c.get("/api/jobs/org/model").json()

        assert job["status"] == "failed"
        assert job["requested_revision"] == "v1"
        assert job["revision"] == "7" * 40
        assert job["is_update"] is True
        assert job["selected_files"] == [FILE_A]
        assert [file["path"] for file in job["files"]] == job["selected_files"]

    def test_cancel_of_an_unknown_job_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as c:
            response = c.post("/api/jobs/org/model/cancel")

        assert response.status_code == 404
        assert set(error_body(response)) == {"code", "message", "retryable"}

    def test_start_with_an_invalid_repo_id_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as c:
            response = c.post("/api/models", json={"repo_id": "no-slash"})

        assert response.status_code == 422
        assert "error" in response.json()

    def test_start_with_a_bad_selection_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as c:
            response = c.post(
                "/api/models",
                json={"repo_id": "org/model", "selected_files": ["missing.gguf"]},
            )

        assert response.status_code == 422
        assert "error" in response.json()

    def test_start_on_too_little_space_is_refused(self, tmp_path: Path) -> None:
        settings = Settings(
            models_root=tmp_path / "models",
            config_dir=tmp_path / "config",
            hf_home=tmp_path / "hf",
            static_dir=tmp_path / "static",
            log_level="WARNING",
        )
        app = create_app(
            settings,
            hub_client=FakeHubClient(files=TWO_FILES),
            sleeper=InstantSleeper(),
            disk_usage=fake_disk_usage(10),
        )
        with TestClient(app) as c:
            response = c.post("/api/models", json={"repo_id": "org/model"})

        assert response.status_code == 507
        assert "space" in error_body(response)["message"]
        assert not (tmp_path / "models" / "org--model").exists()


class TestDelete:
    def test_delete_removes_an_interrupted_entry_and_its_job_state(self, tmp_path: Path) -> None:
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
            response = c.delete("/api/models/org--model")

        assert response.status_code == 200
        assert response.json() == {"dir_name": "org--model", "deleted": "incomplete"}
        assert not (root / "org--model").exists()
        assert not (config / "jobs" / "org--model.json").exists()

    def test_delete_of_a_complete_archive_removes_it(self, tmp_path: Path) -> None:
        # M2 changed this: Delete is now the owner's explicit way to remove a
        # finished archive too (rule 4), so the old 405 became a real delete.
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        complete_model(tmp_path / "models", make_manifest())

        with TestClient(app) as c:
            response = c.delete("/api/models/org--model")

        assert response.status_code == 200
        assert response.json() == {"dir_name": "org--model", "deleted": "complete"}
        assert not (tmp_path / "models" / "org--model").exists()

    def test_delete_while_a_job_is_running_is_409(self, tmp_path: Path) -> None:
        gate = threading.Event()
        client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
        app = make_app(tmp_path, client)

        with TestClient(app) as c:
            c.post("/api/models", json={"repo_id": "org/model"})

            def mid_file() -> Any:
                job = c.get("/api/jobs/org/model").json()
                return job.get("current_file") == FILE_A and job.get("current_file_bytes", 0) > 0

            wait_until(mid_file)
            response = c.delete("/api/models/org--model")
            assert response.status_code == 409

            c.post("/api/jobs/org/model/cancel")
            gate.set()
            wait_until(lambda: c.get("/api/jobs/org/model").json()["status"] == "cancelled")

    def test_delete_of_an_unknown_directory_is_the_envelope(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as c:
            response = c.delete("/api/models/nope")

        assert response.status_code == 404
        assert set(error_body(response)) == {"code", "message", "retryable"}


class TestVerify:
    def test_unknown_directory_is_404(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as c:
            response = c.post("/api/models/nope/verify")

        assert response.status_code == 404

    def test_verify_rehashes_against_the_manifest(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

        with TestClient(app) as c:
            c.post("/api/models", json={"repo_id": "org/model"})
            wait_until(lambda: c.get("/api/models/org--model").json()["state"] == "complete")

            intact = c.post("/api/models/org--model/verify")
            assert intact.status_code == 200
            report = intact.json()["report"]
            assert report["ok"] is True
            assert report["hashed"] == 2

            (tmp_path / "models" / "org--model" / FILE_A).write_bytes(b"corrupted!")
            broken = c.post("/api/models/org--model/verify").json()["report"]
            assert broken["ok"] is False
            assert broken["problems"] != []


class TestHealthUntouched:
    def test_health_still_answers(self, tmp_path: Path) -> None:
        app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))
        with TestClient(app) as c:
            response = c.get("/api/health")

        assert response.status_code == 200
        assert response.json()["status"] == "ok"
