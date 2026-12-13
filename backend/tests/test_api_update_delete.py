"""M2 Update and Delete: the owner's two explicit ways to touch a finished
archive (hard rule 4).

Update always rewrites the same directory, takes its repository id from the
manifest, never deletes a file that disappeared upstream (D14), and leaves the
old manifest in place until the new one is written. Delete removes a finished
archive as well as an interrupted one. Add still refuses an archived model.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hugging_raid.archive.manifest import read_manifest
from hugging_raid.jobs.state import read_job_state, state_path
from hugging_raid.jobs.worker import JobManager
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import FakeHubClient, InstantSleeper, ProcessKilled, fake_disk_usage
from tests.test_api_models import error_body, make_app, wait_until

FILE_A, FILE_B = "model-00001.safetensors", "model-00002.safetensors"
OLD_SHA = "1" * 40
NEW_SHA = "2" * 40
FREE = 10**12


def _archive(tmp_path: Path, files: dict[str, bytes], sha: str) -> None:
    """Run one add job to completion with its own app, sharing the archive."""
    app = make_app(tmp_path, FakeHubClient(files=files, sha=sha))
    with TestClient(app) as client:
        started = client.post("/api/models", json={"repo_id": "org/model"})
        assert started.status_code == 202
        wait_until(lambda: client.get("/api/models/org--model").json()["state"] == "complete")


def _make_manager(tmp_path: Path, client: FakeHubClient) -> JobManager:
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
    )
    return JobManager(
        settings,
        lambda: client,
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(FREE),
    )


async def _run_to_completion(manager: JobManager, repo_id: str = "org/model") -> None:
    task = manager._tasks[repo_id]
    await asyncio.wait_for(task, timeout=10)


# --------------------------------------------------------------------- update


def test_prepare_offers_the_update_with_the_archived_revision(tmp_path: Path) -> None:
    from tests.test_api_models import FREE

    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=NEW_SHA))

    with TestClient(app) as client:
        response = client.post("/api/models/prepare", json={"input": "org/model"})

    assert response.status_code == 200
    body = response.json()
    assert body["already_archived"] is True
    assert body["archived_revision"] == OLD_SHA
    assert body["revision"] == NEW_SHA
    assert body["free_space"] == FREE


def test_update_rewrites_the_same_directory_and_keeps_gone_files(tmp_path: Path) -> None:
    # B is gone upstream at the new revision: it must stay on disk (D14).
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    model_dir = tmp_path / "models" / "org--model"
    initial = read_manifest(model_dir)
    assert initial is not None
    assert initial.updated_at is None
    client = FakeHubClient(files={FILE_A: b"new" * 20}, sha=NEW_SHA)
    manager = _make_manager(tmp_path, client)

    async def run() -> None:
        state = await manager.start_update("org--model")
        assert state.repo_id == "org/model"
        assert state.is_update is True
        await _run_to_completion(manager)

    asyncio.run(run())

    manifest = read_manifest(model_dir)
    assert manifest is not None
    assert manifest.revision == NEW_SHA
    assert manifest.repo_id == "org/model"
    assert manifest.archived_at == initial.archived_at
    assert manifest.updated_at is not None
    assert manifest.updated_at >= initial.archived_at
    assert [file.path for file in manifest.files] == [FILE_A]
    assert [file.path for file in manifest.upstream_files] == [FILE_A]
    assert (model_dir / FILE_B).exists(), "a file gone upstream is never deleted"
    assert (model_dir / FILE_A).read_bytes() == b"new" * 20
    assert read_job_state(state_path(tmp_path / "config", "org/model")) is None
    assert client.download_log == [FILE_A]

    app = make_app(tmp_path, client)
    with TestClient(app) as api_client:
        listing = api_client.get("/api/models").json()["models"][0]
        detail = api_client.get("/api/models/org--model").json()
    assert listing["archived_at"] == initial.archived_at
    assert listing["updated_at"] == manifest.updated_at
    assert detail["archived_at"] == initial.archived_at
    assert detail["updated_at"] == manifest.updated_at


def test_add_on_an_archived_model_is_refused_and_touches_nothing(tmp_path: Path) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    manifest_file = tmp_path / "models" / "org--model" / "hugging-raid.manifest.json"
    before = manifest_file.read_bytes()
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=NEW_SHA))

    with TestClient(app) as client:
        response = client.post("/api/models", json={"repo_id": "org/model"})
        entries = [entry.name for entry in (tmp_path / "models").iterdir()]

    assert response.status_code == 409
    assert error_body(response)["code"] == "conflict"
    assert manifest_file.read_bytes() == before
    assert entries == ["org--model"]


def test_update_over_the_api_takes_the_body_but_not_a_repo_id(tmp_path: Path) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"new" * 20}, sha=NEW_SHA))

    with TestClient(app) as client:
        response = client.post(
            "/api/models/org--model/update", json={"revision": "v2", "selected_files": [FILE_A]}
        )

        assert response.status_code == 202
        assert response.json() == {
            "repo_id": "org/model",
            "dir_name": "org--model",
            "status": "in_progress",
        }
        # The Detail answers from the scan's copy of the archive (D29), and
        # until the job has written the new manifest that copy is, rightly,
        # the old complete one. So wait for the new revision: it is also the
        # proof that the finished job refreshed the copy.
        wait_until(lambda: client.get("/api/models/org--model").json()["revision"] == NEW_SHA)
        detail = client.get("/api/models/org--model").json()

    assert detail["revision"] == NEW_SHA
    assert detail["requested_revision"] == "v2"
    assert [file["path"] for file in detail["files"]] == [FILE_A]


def test_an_update_job_view_carries_is_update_and_its_revisions(tmp_path: Path) -> None:
    import threading

    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"new" * 20}, sha=NEW_SHA, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as c:
        response = c.post(
            "/api/models/org--model/update",
            json={"revision": "v2", "selected_files": [FILE_A]},
        )
        assert response.status_code == 202
        wait_until(lambda: c.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)
        job = c.get("/api/jobs/org/model").json()

        assert job["is_update"] is True
        assert job["requested_revision"] == "v2"
        assert job["revision"] == NEW_SHA
        assert job["selected_files"] == [FILE_A]
        assert [file["path"] for file in job["files"]] == job["selected_files"]

        c.post("/api/jobs/org/model/cancel")
        gate.set()
        wait_until(lambda: c.get("/api/jobs/org/model").json()["status"] == "cancelled")


def test_update_of_a_directory_that_is_not_complete_is_refused(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}))
    model_dir = tmp_path / "models" / "org--model"
    model_dir.mkdir(parents=True)
    (model_dir / FILE_A).write_bytes(b"a" * 5)

    with TestClient(app) as client:
        response = client.post("/api/models/org--model/update", json={})

    assert response.status_code == 409
    assert "not a complete archive" in error_body(response)["message"]
    assert (model_dir / FILE_A).exists()


def test_update_of_an_unknown_or_unsafe_name_is_a_404(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}))

    with TestClient(app) as client:
        unknown = client.post("/api/models/nope/update", json={})
        unsafe = client.post("/api/models/%2e%2e/update", json={})

    assert unknown.status_code == 404
    assert unsafe.status_code == 404


def test_update_while_a_job_is_running_is_refused(tmp_path: Path) -> None:
    import threading

    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as c:
        c.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: c.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)
        response = c.post("/api/models/org--model/update", json={})
        # The directory exists but has no manifest yet: resume or delete instead.
        assert response.status_code == 409
        assert "not a complete archive" in error_body(response)["message"]

        c.post("/api/jobs/org/model/cancel")
        gate.set()
        wait_until(lambda: c.get("/api/jobs/org/model").json()["status"] == "cancelled")


def test_a_running_job_for_the_same_name_blocks_an_update(tmp_path: Path) -> None:
    import threading

    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"new" * 20}, sha=NEW_SHA, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as c:
        first = c.post("/api/models/org--model/update", json={})
        assert first.status_code == 202
        wait_until(lambda: c.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)

        second = c.post("/api/models/org--model/update", json={})
        assert second.status_code == 409

        c.post("/api/jobs/org/model/cancel")
        gate.set()
        wait_until(lambda: c.get("/api/jobs/org/model").json()["status"] == "cancelled")


def test_a_failed_update_says_the_archive_may_no_longer_match_its_manifest(
    tmp_path: Path,
) -> None:
    from hugging_raid.hub.contract import HubServerError

    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    client = FakeHubClient(
        files={FILE_A: b"new" * 20, FILE_B: b"b" * 40},
        sha=NEW_SHA,
        download_failures={FILE_A: [HubServerError("down", 500)] * 5},
    )
    manager = _make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start_update("org--model")
        await _run_to_completion(manager)

    asyncio.run(run())

    state = read_job_state(state_path(tmp_path / "config", "org/model"))
    assert state is not None and state.status == "failed"
    assert "still reports its old revision" in (state.error or "")
    assert OLD_SHA in (state.error or "")
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None and manifest.revision == OLD_SHA


def test_an_interrupted_update_resumes_like_any_job(tmp_path: Path) -> None:
    # kill -9 in the middle of an update: the old manifest is still there, and
    # the restart must resume the update instead of discarding its state.
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    killed = FakeHubClient(
        files={FILE_A: b"new" * 20, FILE_B: b"b" * 40},
        sha=NEW_SHA,
        kill_on=FILE_B,
    )
    manager = _make_manager(tmp_path, killed)

    async def first_run() -> None:
        await manager.start_update("org--model")
        with pytest.raises(ProcessKilled):
            await asyncio.wait_for(manager._tasks["org/model"], timeout=10)

    asyncio.run(first_run())
    state = read_job_state(state_path(tmp_path / "config", "org/model"))
    assert state is not None
    assert state.status == "in_progress"
    assert state.is_update is True
    assert read_manifest(tmp_path / "models" / "org--model") is not None

    fresh = FakeHubClient(files={FILE_A: b"new" * 20, FILE_B: b"b" * 40}, sha=NEW_SHA)
    resumed_manager = _make_manager(tmp_path, fresh)

    async def second_run() -> None:
        assert await resumed_manager.resume_all() == 1
        await _run_to_completion(resumed_manager)

    asyncio.run(second_run())
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    assert manifest.revision == NEW_SHA
    # The finished file was not fetched again.
    assert fresh.download_log == [FILE_B]


def test_the_space_check_stays_conservative_on_update(tmp_path: Path) -> None:
    from hugging_raid.jobs.worker import NotEnoughSpace

    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    client = FakeHubClient(files={FILE_A: b"new" * 20, FILE_B: b"b" * 40}, sha=NEW_SHA)
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
    )
    manager = JobManager(
        settings, lambda: client, sleeper=InstantSleeper(), disk_usage=fake_disk_usage(10)
    )

    async def run() -> None:
        with pytest.raises(NotEnoughSpace):
            await manager.start_update("org--model")

    asyncio.run(run())
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None and manifest.revision == OLD_SHA
    assert read_job_state(state_path(tmp_path / "config", "org/model")) is None


def test_a_manifest_name_conflict_is_refused_on_update_too(tmp_path: Path) -> None:
    from hugging_raid.archive.manifest import MANIFEST_NAME
    from hugging_raid.jobs.worker import ManifestNameConflict

    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    client = FakeHubClient(files={FILE_A: b"new" * 20, MANIFEST_NAME: b"junk"}, sha=NEW_SHA)
    manager = _make_manager(tmp_path, client)

    async def run() -> None:
        with pytest.raises(ManifestNameConflict):
            await manager.start_update("org--model")

    asyncio.run(run())
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None and manifest.revision == OLD_SHA


# --------------------------------------------------------------------- delete


def test_delete_removes_a_complete_archive_and_its_job_state(tmp_path: Path) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}))

    with TestClient(app) as client:
        response = client.delete("/api/models/org--model")
        listing = client.get("/api/models").json()

    assert response.status_code == 200
    assert response.json() == {"dir_name": "org--model", "deleted": "complete"}
    assert not (tmp_path / "models" / "org--model").exists()
    assert not (tmp_path / "config" / "jobs" / "org--model.json").exists()
    assert listing["models"] == []


def test_delete_of_a_symlinked_entry_removes_only_the_link(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}))
    root = tmp_path / "models"
    root.mkdir(parents=True)
    target = tmp_path / "elsewhere"
    target.mkdir()
    (target / FILE_A).write_bytes(b"a" * 5)
    (root / "linked--model").symlink_to(target)

    with TestClient(app) as client:
        response = client.delete("/api/models/linked--model")

    assert response.status_code == 200
    assert response.json()["deleted"] == "incomplete"
    assert not (root / "linked--model").exists()
    assert (target / FILE_A).exists()
