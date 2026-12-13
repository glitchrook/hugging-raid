"""The scan's copy of each archive, which the Detail answers from (D29).

The archive root can be a disk that spins down, so an open row must not wait
for it. The copy is a read cache and never the truth: these tests pin what
makes it, refreshes it, drops it, and where it is allowed to be behind.
"""

from __future__ import annotations

import shutil
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from hugging_raid.archive.detail_cache import (
    details_dir,
    read_detail_cache,
    write_detail_cache,
)
from hugging_raid.archive.manifest import (
    ArchivedFile,
    HubBlock,
    Manifest,
    ToolBlock,
    UpstreamFile,
    read_manifest,
    write_manifest,
)
from hugging_raid.archive.scanner import ScanResult, scan_library
from hugging_raid.classify import classify
from hugging_raid.classify.classifier import Classification
from hugging_raid.classify.reader import repository_file_reader
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import make_app, wait_until
from tests.test_api_update_delete import FILE_A, FILE_B, NEW_SHA, OLD_SHA, _archive

MODEL_DIR = "org--model"


def _copy_of(tmp_path: Path) -> Path:
    return details_dir(tmp_path / "config") / f"{MODEL_DIR}.json"


def _take_the_disk_away(tmp_path: Path) -> Path:
    """The archive root cannot be read: a disk asleep, or unplugged."""
    model_dir = tmp_path / "models" / MODEL_DIR
    away = tmp_path / "elsewhere" / MODEL_DIR
    away.parent.mkdir(parents=True, exist_ok=True)
    model_dir.rename(away)
    return away


def _list(client: TestClient) -> list[str]:
    response = client.get("/api/models")
    assert response.status_code == 200
    return [model["dir_name"] for model in response.json()["models"]]


def test_an_open_row_is_answered_from_the_copy_and_never_waits_for_the_disk(
    tmp_path: Path,
) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        assert _list(client) == [MODEL_DIR], "the scan reads the archive and keeps the copy"
        assert _copy_of(tmp_path).is_file()
        _take_the_disk_away(tmp_path)

        response = client.get(f"/api/models/{MODEL_DIR}")

    assert response.status_code == 200
    detail = response.json()
    assert detail["state"] == "complete"
    assert detail["revision"] == OLD_SHA
    assert [file["path"] for file in detail["files"]] == [FILE_A, FILE_B]
    assert detail["format"] == ["safetensors"], "the labels the scan derived are in the copy too"


def test_the_scan_is_still_the_truth_about_what_exists(tmp_path: Path) -> None:
    """A model removed by hand is gone at the next scan, copy included."""
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        _list(client)
        _take_the_disk_away(tmp_path)
        assert client.get(f"/api/models/{MODEL_DIR}").status_code == 200

        assert _list(client) == []

        assert not _copy_of(tmp_path).exists()
        assert client.get(f"/api/models/{MODEL_DIR}").status_code == 404


def test_a_manifest_changed_by_hand_is_seen_at_the_next_scan(tmp_path: Path) -> None:
    """Between two scans the copy may be behind; a scan always catches up."""
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    model_dir = tmp_path / "models" / MODEL_DIR
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        _list(client)
        manifest = read_manifest(model_dir)
        assert manifest is not None
        write_manifest(model_dir, manifest.model_copy(update={"requested_revision": "v2"}))

        assert client.get(f"/api/models/{MODEL_DIR}").json()["requested_revision"] == "main"
        _list(client)
        assert client.get(f"/api/models/{MODEL_DIR}").json()["requested_revision"] == "v2"


def test_a_finished_job_refreshes_the_copy(tmp_path: Path) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"new" * 20}, sha=NEW_SHA))

    with TestClient(app) as client:
        assert _list(client) == [MODEL_DIR]
        assert client.get(f"/api/models/{MODEL_DIR}").json()["revision"] == OLD_SHA
        started = client.post(
            f"/api/models/{MODEL_DIR}/update", json={"revision": "v2", "selected_files": [FILE_A]}
        )
        assert started.status_code == 202
        wait_until(lambda: client.get(f"/api/models/{MODEL_DIR}").json()["revision"] == NEW_SHA)
        _take_the_disk_away(tmp_path)

        detail = client.get(f"/api/models/{MODEL_DIR}").json()

    assert detail["state"] == "complete"
    assert detail["requested_revision"] == "v2"
    assert [file["path"] for file in detail["files"]] == [FILE_A]


def test_deleting_a_model_forgets_its_copy(tmp_path: Path) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        _list(client)
        assert _copy_of(tmp_path).is_file()
        response = client.delete(f"/api/models/{MODEL_DIR}")

    assert response.status_code == 200
    assert not _copy_of(tmp_path).exists()
    assert client.get(f"/api/models/{MODEL_DIR}").status_code == 404


def test_without_a_copy_the_detail_reads_the_archive_and_keeps_one(tmp_path: Path) -> None:
    """The first open after an upgrade, or of a model the scan has not seen."""
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    # The job's own refresh is not what is under test: start from no copy.
    _copy_of(tmp_path).unlink()
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        assert client.get(f"/api/models/{MODEL_DIR}").json()["state"] == "complete"
        assert _copy_of(tmp_path).is_file(), "the slow read was made once and kept"
        _take_the_disk_away(tmp_path)
        assert client.get(f"/api/models/{MODEL_DIR}").status_code == 200


# ------------------------------------------------------------ the files themselves


def _manifest_of(tmp_path: Path) -> Manifest:
    return Manifest(
        repo_id="org/model",
        requested_revision="main",
        revision=OLD_SHA,
        archived_at="2026-12-09T00:00:00Z",
        upstream_files=[UpstreamFile(path=FILE_A, size=40)],
        files=[ArchivedFile(path=FILE_A, size=40, sha256="a" * 64)],
        total_size=40,
        hub=HubBlock(),
        tool=ToolBlock(version="0", huggingface_hub="0"),
    )


def _classification() -> Classification:
    return Classification(format=["pytorch"], quantization=["unknown"], runtime=["transformers"])


def test_a_copy_that_did_not_change_is_not_written_again(tmp_path: Path) -> None:
    manifest = _manifest_of(tmp_path)
    write_detail_cache(tmp_path / "config", "org--model", manifest, _classification())
    before = _copy_of(tmp_path).stat().st_mtime_ns

    write_detail_cache(tmp_path / "config", "org--model", manifest, _classification())

    assert _copy_of(tmp_path).stat().st_mtime_ns == before
    cached = read_detail_cache(tmp_path / "config", "org--model")
    assert cached is not None and cached.manifest == manifest
    assert cached.format == ["pytorch"] and "unknown" in cached.quantization


def test_an_unreadable_copy_is_ignored_with_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _copy_of(tmp_path).parent.mkdir(parents=True)
    _copy_of(tmp_path).write_text("{not json", encoding="utf-8")

    with caplog.at_level("WARNING"):
        assert read_detail_cache(tmp_path / "config", "org--model") is None
    assert "the copy of org--model cannot be read" in caplog.text


@pytest.mark.parametrize("name", ["../etc", "a/b", "", ".hidden"])
def test_a_copy_is_never_written_outside_its_directory(tmp_path: Path, name: str) -> None:
    with pytest.raises(Exception):  # noqa: B017 - the refusal is what matters, not its type
        write_detail_cache(tmp_path / "config", name, _manifest_of(tmp_path), _classification())

    assert list(details_dir(tmp_path / "config").glob("*")) == []


def test_the_copy_holds_what_the_classifier_said_for_the_real_files(tmp_path: Path) -> None:
    model_dir = tmp_path / "model"
    model_dir.mkdir()
    (model_dir / FILE_A).write_bytes(b"a" * 40)
    (model_dir / "config.json").write_text('{"model_type": "bert"}', encoding="utf-8")
    manifest = _manifest_of(tmp_path)

    classification = classify(manifest, repository_file_reader(model_dir))
    write_detail_cache(tmp_path / "config", "org--model", manifest, classification)

    cached = read_detail_cache(tmp_path / "config", "org--model")
    assert cached is not None and cached.classification() == classification


# ------------------------------------------------- the list, from the copies


def _forbid_the_disks(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make any real scan of the archive root fail the test; return its call log."""
    calls: list[str] = []

    def forbidden(models_root: Path, config_dir: Path) -> ScanResult:
        calls.append("scanned")
        raise AssertionError("the archive root was read")

    monkeypatch.setattr("hugging_raid.archive.detail_cache.scan_library", forbidden)
    return calls


def _names(body: dict[str, Any]) -> list[tuple[str, str]]:
    return [(model["dir_name"], model["state"]) for model in body["models"]]


def test_the_list_is_read_from_the_copies_and_never_touches_the_archive_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        # Armed after the start: every start scans once, and that is not under test.
        scans = _forbid_the_disks(monkeypatch)
        listed = client.get("/api/models", params={"scan": "false"})

    assert scans == []
    assert listed.status_code == 200
    assert _names(listed.json()) == [(MODEL_DIR, "complete")]
    model = listed.json()["models"][0]
    assert model["revision"] == OLD_SHA
    assert model["format"] == ["safetensors"], "the labels come from the copy too"


def test_only_an_asked_for_scan_looks_at_the_disks_and_the_copies_follow_it(
    tmp_path: Path,
) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        assert _names(client.get("/api/models").json()) == [(MODEL_DIR, "complete")]
        _take_the_disk_away(tmp_path)

        # Not asked: the copies answer, as the page and its polls do.
        assert _names(client.get("/api/models?scan=false").json()) == [(MODEL_DIR, "complete")]
        # Asked: the truth, and the copies are made to say it.
        assert _names(client.get("/api/models?scan=true").json()) == []
        assert not _copy_of(tmp_path).exists()
        assert _names(client.get("/api/models?scan=false").json()) == []


def test_a_job_that_starts_gives_its_model_a_row_before_the_directory_exists(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    gate = threading.Event()
    hub = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate, chunk_delay=0.02)
    app = make_app(tmp_path, hub)

    with TestClient(app) as client:
        scans = _forbid_the_disks(monkeypatch)
        assert client.post("/api/models", json={"repo_id": "org/model"}).status_code == 202
        while_running = client.get("/api/models", params={"scan": "false"}).json()

        gate.set()
        wait_until(lambda: client.get(f"/api/models/{MODEL_DIR}").json()["revision"] == hub.sha)
        after = client.get("/api/models", params={"scan": "false"}).json()

    assert scans == []
    assert _names(while_running) == [(MODEL_DIR, "in_progress")]
    assert _names(after) == [(MODEL_DIR, "complete")]


def test_the_first_read_without_any_copy_scans_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    shutil.rmtree(_copy_of(tmp_path).parent)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))
    real = scan_library
    scans: list[int] = []

    def counted(models_root: Path, config_dir: Path) -> ScanResult:
        scans.append(1)
        return real(models_root, config_dir)

    monkeypatch.setattr("hugging_raid.archive.detail_cache.scan_library", counted)

    with TestClient(app) as client:
        first = client.get("/api/models", params={"scan": "false"}).json()
        second = client.get("/api/models", params={"scan": "false"}).json()

    assert _names(first) == [(MODEL_DIR, "complete")]
    assert _names(second) == [(MODEL_DIR, "complete")]
    assert scans == [1], "once at the startup this test's client made, never again"


def test_every_start_scans_the_archive_root_once(tmp_path: Path) -> None:
    _archive(tmp_path, {FILE_A: b"a" * 40, FILE_B: b"b" * 40}, OLD_SHA)
    shutil.rmtree(_copy_of(tmp_path).parent)
    app = make_app(tmp_path, FakeHubClient(files={FILE_A: b"a" * 40}, sha=OLD_SHA))

    with TestClient(app) as client:
        # No request has been made yet: the start itself made the copies.
        assert _copy_of(tmp_path).is_file()
        assert client.get("/api/models", params={"scan": "false"}).status_code == 200
