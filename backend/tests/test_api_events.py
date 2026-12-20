"""The job event stream: the live progress of M2, over server-sent events.

Frames are exactly as they go on the wire: ``event: job`` with the JobView
JSON, one ``event: done`` with JobDone, and ``: keep-alive`` comments. The
stream polls the job manager, so these tests shrink the poll, coalescing and
keep-alive intervals to test-time values.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import hugging_raid.api.routes as routes
from hugging_raid.archive.manifest import HubBlock
from hugging_raid.jobs.state import new_job_state, write_job_state
from tests.fixtures.fake_hub import FakeHubClient
from tests.test_api_models import error_body, make_app, wait_until
from tests.test_scanner import complete_model, make_manifest

FILE_A = "model-00001.safetensors"


@pytest.fixture(autouse=True)
def _fast_stream(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stream intervals small enough to test, still in the production shape."""
    monkeypatch.setattr(routes, "_POLL_INTERVAL_SECONDS", 0.01)
    monkeypatch.setattr(routes, "_JOB_EVENT_INTERVAL_SECONDS", 0.0)
    monkeypatch.setattr(routes, "_KEEP_ALIVE_SECONDS", 0.05)


def _frames(lines: list[str]) -> list[list[str]]:
    """The SSE frames of *lines*: one list of frame lines per frame."""
    frames: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line == "":
            if current:
                frames.append(current)
                current = []
        else:
            current.append(line)
    if current:
        frames.append(current)
    return frames


def _data(frame: list[str]) -> Any:
    """The ``data:`` payload of one frame, parsed."""
    (payload,) = [line.removeprefix("data: ") for line in frame if line.startswith("data: ")]
    return json.loads(payload)


def test_a_finished_archive_gets_done_complete_at_once_and_closes(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    complete_model(tmp_path / "models", make_manifest())

    with TestClient(app) as client, client.stream("GET", "/api/jobs/org/model/events") as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        text = response.read().decode("utf-8")

    assert text == (
        "event: done\n"
        'data: {"repo_id":"org/model","dir_name":"org--model","outcome":"complete",'
        '"error":null}\n\n'
    )
    assert response.is_closed


def test_no_job_no_state_and_no_model_is_a_404_envelope(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())

    with TestClient(app) as client:
        for repo_id in ("org/gone", "noslash", "a/b/c"):
            response = client.get(f"/api/jobs/{repo_id}/events")
            assert response.status_code == 404, repo_id
            assert set(error_body(response)) == {"code", "message", "retryable"}


def test_a_failed_job_sends_the_view_then_done_failed(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    root, config = tmp_path / "models", tmp_path / "config"
    (root / "org--model").mkdir(parents=True)
    state = _failed_state(config)

    with TestClient(app) as client, client.stream("GET", "/api/jobs/org/model/events") as response:
        text = response.read().decode("utf-8")

    frames = _frames(text.splitlines())
    assert [frame[0] for frame in frames] == ["event: job", "event: done"]
    job = _data(frames[0])
    assert job["repo_id"] == "org/model"
    assert job["dir_name"] == "org--model"
    assert job["status"] == "failed"
    assert job["error"] == state.error
    assert job["running"] is False
    assert job["requested_revision"] == "main"
    assert job["revision"] == "3" * 40
    assert job["is_update"] is False
    assert job["selected_files"] == []
    assert _data(frames[1]) == {
        "repo_id": "org/model",
        "dir_name": "org--model",
        "outcome": "failed",
        "error": "downloading failed",
    }


def test_a_live_job_streams_then_ends_with_done_complete(tmp_path: Path) -> None:
    gate = threading.Event()
    # The chunk delay keeps the download alive across several stream polls, so
    # byte progress is genuinely observable.
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate, chunk_delay=0.05)
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: as_client.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)

        with as_client.stream("GET", "/api/jobs/org/model/events") as response:
            assert response.status_code == 200
            lines: list[str] = []
            for line in response.iter_lines():
                lines.append(line)
                if any(entry == "event: job" for entry in lines):
                    gate.set()

    frames = _frames(lines)
    assert frames[0][0] == "event: job"
    job_frames = [frame for frame in frames if frame[0] == "event: job"]
    assert len(job_frames) >= 2, "byte progress must be visible while it happens"
    assert frames[-1][0] == "event: done"
    assert _data(frames[-1])["outcome"] == "complete"
    assert _data(frames[-1])["dir_name"] == "org--model"


def test_the_first_frame_is_the_same_json_the_job_route_returns(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: as_client.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)
        expected = as_client.get("/api/jobs/org/model").json()

        with as_client.stream("GET", "/api/jobs/org/model/events") as response:
            first_frame: list[str] = []
            lines = response.iter_lines()
            for line in lines:
                first_frame.append(line)
                if line == "":
                    break
            gate.set()
            rest = list(lines)

    assert first_frame[0] == "event: job"
    payload = first_frame[1].removeprefix("data: ")
    view = json.loads(payload)
    # The route's answer and the frame's data are the same model, field for
    # field; only the current byte count can have moved on between the two
    # reads while the download is gated.
    assert view["repo_id"] == expected["repo_id"]
    assert view["dir_name"] == expected["dir_name"]
    assert view["files"] == expected["files"]
    assert view["files_done"] == expected["files_done"]
    assert view["bytes_total"] == expected["bytes_total"]
    assert "event: done" in rest


def test_byte_progress_counts_finished_files_and_the_current_one(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(
        files={"one.gguf": b"1" * 32, "two.gguf": b"2" * 64},
        gate_file="two.gguf",
        gate=gate,
    )
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(
            lambda: as_client.get("/api/jobs/org/model").json()["current_file"] == "two.gguf"
        )
        view = as_client.get("/api/jobs/org/model").json()
        gate.set()
        wait_until(lambda: as_client.get("/api/models/org--model").json()["state"] == "complete")

    assert view["dir_name"] == "org--model"
    assert view["files_total"] == 2
    assert view["bytes_total"] == 96
    assert view["bytes_done"] >= 32
    assert [entry["path"] for entry in view["files"]] == ["one.gguf", "two.gguf"]
    assert {entry["status"] for entry in view["files"]} <= {"pending", "downloaded", "done"}


def test_ordinary_frames_are_coalesced_but_a_stream_never_stalls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "_JOB_EVENT_INTERVAL_SECONDS", 3600.0)
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)
    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: as_client.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)
        with as_client.stream("GET", "/api/jobs/org/model/events") as response:
            lines: list[str] = []
            for line in response.iter_lines():
                lines.append(line)
                if any(entry == "event: job" for entry in lines):
                    gate.set()

    frames = _frames(lines)
    job_frames = [frame for frame in frames if frame[0] == "event: job"]
    assert len(job_frames) == 1, "the burst of progress is coalesced into the first frame"
    assert frames[-1][0] == "event: done"


def test_a_status_change_is_sent_at_once_even_while_coalesced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(routes, "_JOB_EVENT_INTERVAL_SECONDS", 3600.0)
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: as_client.get("/api/jobs/org/model").json()["current_file_bytes"] > 0)

        with as_client.stream("GET", "/api/jobs/org/model/events") as response:
            lines: list[str] = []
            for line in response.iter_lines():
                lines.append(line)
                if any(entry == "event: job" for entry in lines):
                    as_client.post("/api/jobs/org/model/cancel")
                    gate.set()

    frames = _frames(lines)
    job_frames = [frame for frame in frames if frame[0] == "event: job"]
    assert [frame[0] for frame in frames] == ["event: job", "event: job", "event: done"]
    assert _data(job_frames[0])["status"] == "in_progress"
    assert _data(job_frames[1])["status"] == "paused"
    assert _data(frames[-1])["outcome"] == "paused"


def test_a_keep_alive_comment_arrives_while_nothing_changes(tmp_path: Path) -> None:
    # The gate opens after a delay, so even a broken keep-alive cannot hang the
    # test: the stream ends when the job does.
    gate = threading.Event()
    threading.Timer(0.2, gate.set).start()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: as_client.get("/api/jobs/org/model").json()["current_file"] == FILE_A)
        with as_client.stream("GET", "/api/jobs/org/model/events") as response:
            lines = list(response.iter_lines())

    assert ": keep-alive" in lines


def test_head_answers_the_headers_without_starting_a_stream(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    app = make_app(tmp_path, client)

    with TestClient(app) as as_client:
        as_client.post("/api/models", json={"repo_id": "org/model"})
        wait_until(lambda: as_client.get("/api/jobs/org/model").json()["current_file"] == FILE_A)

        head = as_client.head("/api/jobs/org/model/events")

        assert head.status_code == 200
        assert head.headers["content-type"].startswith("text/event-stream")
        assert head.headers["cache-control"] == "no-cache"
        assert head.content == b""
        assert head.is_closed
        # The job itself is untouched: no stream was started for the HEAD.
        assert as_client.get("/api/jobs/org/model").json()["running"] is True
        gate.set()
        wait_until(lambda: as_client.get("/api/models/org--model").json()["state"] == "complete")


def test_the_stream_is_documented_with_jobdone_and_jobview(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient())
    spec = app.openapi()

    operation = spec["paths"]["/api/jobs/{repo_id}/events"]["get"]
    assert "text/event-stream" in operation["responses"]["200"]["content"]
    assert "JobDone" in operation["responses"]["200"]["description"]
    schemas = spec["components"]["schemas"]
    for name in ("JobDone", "JobView"):
        assert name in schemas
    assert set(schemas["JobDone"]["properties"]) == {
        "repo_id",
        "dir_name",
        "outcome",
        "error",
    }
    assert set(schemas["JobView"]["properties"]) == {
        "repo_id",
        "dir_name",
        "status",
        "error",
        "running",
        "files_done",
        "files_total",
        "bytes_done",
        "bytes_total",
        "current_file",
        "current_file_bytes",
        "current_file_total",
        "files",
        "requested_revision",
        "revision",
        "is_update",
        "override_schedule",
        "selected_files",
    }


def _failed_state(config: Path) -> Any:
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
    return state
