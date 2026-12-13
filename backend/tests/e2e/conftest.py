"""Deploy the image under test with two named volumes and talk to its API."""

from __future__ import annotations

import json
import os
import subprocess
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import TypedDict, cast

import pytest

from tests.e2e.volume_check import Expectations, VolumeFacts
from tests.image.conftest import (
    CONTAINER_PORT,
    Docker,
    docker_is_usable,
    image_is_built,
    image_name,
)

HERE = Path(__file__).parent
NAME_PREFIX = "hugging-raid-test-e2e-"
HEALTH_TIMEOUT_SECONDS = 120.0
JOB_TIMEOUT_SECONDS = 300.0


class StartResponse(TypedDict):
    """The 202 body of ``POST /api/models``."""

    repo_id: str
    dir_name: str
    status: str


class JobResponse(TypedDict):
    """The fields of ``GET /api/jobs/{repo_id}`` this suite polls."""

    status: str
    running: bool
    error: str | None
    bytes_done: int
    bytes_total: int
    files_done: int
    files_total: int
    current_file: str | None
    current_file_bytes: int
    current_file_total: int
    dir_name: str
    repo_id: str


class Deployment:
    """One running container, its published port and its two volumes."""

    def __init__(
        self,
        docker: Docker,
        container: str,
        port: int,
        config_volume: str,
        models_volume: str,
    ) -> None:
        self.docker = docker
        self.container = container
        self.port = port
        self.config_volume = config_volume
        self.models_volume = models_volume

    def start_archive(self, repo_id: str, selected_files: list[str] | None) -> StartResponse:
        payload = {
            "repo_id": repo_id,
            "revision": None,
            "selected_files": selected_files,
        }
        status, body = self._request_json("POST", "/api/models", payload)
        assert status == 202, f"POST /api/models for {repo_id!r}: {status} {body!r}"
        return cast(StartResponse, _object(body))

    def job(self, repo_id: str) -> JobResponse | None:
        path = f"/api/jobs/{urllib.parse.quote(repo_id, safe='/')}"
        status, body = self._request_json("GET", path, None)
        if status == 404:
            return None
        assert status == 200, f"GET {path}: {status} {body!r}"
        return cast(JobResponse, _object(body))

    def model_detail(self, dir_name: str) -> dict[str, object]:
        path = f"/api/models/{urllib.parse.quote(dir_name, safe='')}"
        status, body = self._request_json("GET", path, None)
        assert status == 200, f"GET {path}: {status} {body!r}"
        return _object(body)

    def wait_for_job(self, repo_id: str, dir_name: str) -> dict[str, object]:
        """Poll the job until its route is gone and the model is complete."""
        deadline = time.monotonic() + JOB_TIMEOUT_SECONDS
        last: JobResponse | None = None
        while time.monotonic() < deadline:
            job = self.job(repo_id)
            if job is not None:
                last = job
                if job["status"] != "in_progress":
                    raise AssertionError(f"job for {repo_id!r} ended: {job!r}")
            else:
                detail = self.model_detail(dir_name)
                if detail.get("state") == "complete":
                    return detail
                raise AssertionError(f"job for {repo_id!r} vanished: {detail!r}")
            time.sleep(0.2)
        raise AssertionError(f"job for {repo_id!r} timed out; last view: {last!r}")

    def wait_for_running_bytes(self, repo_id: str, dir_name: str) -> JobResponse | None:
        """Wait for live byte progress; None when the job completed first."""
        deadline = time.monotonic() + 60.0
        last: JobResponse | None = None
        while time.monotonic() < deadline:
            job = self.job(repo_id)
            if job is not None:
                last = job
                if job["running"] and job["current_file_bytes"] > 0:
                    return job
            else:
                detail = self.model_detail(dir_name)
                if detail.get("state") == "complete":
                    return None
            time.sleep(0.05)
        raise AssertionError(f"no byte progress for {repo_id!r}; last view: {last!r}")

    def kill(self) -> None:
        completed = self.docker.run(["kill", self.container])
        assert completed.returncode == 0, completed.stdout + completed.stderr

    def start(self) -> None:
        completed = self.docker.run(["start", self.container])
        assert completed.returncode == 0, completed.stdout + completed.stderr
        self.docker.wait_for_health(self.port, timeout_seconds=HEALTH_TIMEOUT_SECONDS)

    def read_volume(self, expectations: Expectations) -> VolumeFacts:
        """Run volume_check.py in the image, with both volumes read-only."""
        script = (HERE / "volume_check.py").read_text(encoding="utf-8")
        reader = _new_name("check")
        try:
            completed = subprocess.run(
                [
                    "docker",
                    "run",
                    "--rm",
                    "--name",
                    reader,
                    "--interactive",
                    "--pull",
                    "never",
                    "--entrypoint",
                    "python",
                    "-v",
                    f"{self.config_volume}:/config:ro",
                    "-v",
                    f"{self.models_volume}:/models:ro",
                    self.docker.image,
                    "-",
                    json.dumps(expectations),
                ],
                input=script,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
        finally:
            # --rm normally does this; a timeout must not leave the reader behind.
            self.docker.run(["rm", "--force", reader])
        assert completed.returncode == 0, completed.stdout + completed.stderr
        loaded: object = json.loads(completed.stdout)
        return cast(VolumeFacts, loaded)

    def _request_json(
        self, method: str, path: str, payload: Mapping[str, object] | None
    ) -> tuple[int, object]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers, method=method
        )
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                body: object = json.loads(response.read().decode("utf-8"))
                return response.status, body
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "replace")
            try:
                body = json.loads(raw)
            except json.JSONDecodeError:
                body = raw
            return exc.code, body


def _object(value: object) -> dict[str, object]:
    if not isinstance(value, dict):
        raise AssertionError(f"expected a JSON object, got {value!r}")
    return value


def _new_name(kind: str) -> str:
    return f"{NAME_PREFIX}{kind}-{uuid.uuid4().hex[:12]}"


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip this folder when the opted-in run cannot use Docker or the image."""
    if os.environ.get("HFRAID_E2E") != "1":
        return
    ours = [item for item in items if Path(str(item.path)).is_relative_to(HERE)]
    if not ours:
        return
    image = image_name()
    get_image = (
        f"get it with docker compose pull (IMAGE set to {image}) or make build IMAGE={image}"
    )
    if not docker_is_usable():
        reason = f"Docker is not available; these tests need the daemon; {get_image}"
    elif not image_is_built(image):
        reason = f"image {image} is not present locally; {get_image}"
    else:
        return
    for item in ours:
        item.add_marker(pytest.mark.skip(reason=reason))


@pytest.fixture
def deployment() -> Iterator[Deployment]:
    """One fresh container and two fresh named volumes, removed afterwards."""
    docker = Docker(image_name())
    config_volume = _new_name("config")
    models_volume = _new_name("models")
    container = _new_name("app")
    created_volumes: list[str] = []
    try:
        for volume in (config_volume, models_volume):
            created = docker.run(["volume", "create", volume])
            assert created.returncode == 0, created.stdout + created.stderr
            created_volumes.append(volume)
        port = docker.free_port()
        run = docker.run(
            [
                "run",
                "--detach",
                "--name",
                container,
                "-e",
                "PUID=1001",
                "-e",
                "PGID=1002",
                "-e",
                "UMASK=002",
                "-v",
                f"{config_volume}:/config",
                "-v",
                f"{models_volume}:/models",
                "-p",
                f"127.0.0.1:{port}:{CONTAINER_PORT}",
                docker.image,
            ]
        )
        assert run.returncode == 0, run.stdout + run.stderr
        docker.wait_for_health(port, timeout_seconds=HEALTH_TIMEOUT_SECONDS)
        yield Deployment(docker, container, port, config_volume, models_volume)
    finally:
        docker.run(["rm", "--force", container])
        for volume in created_volumes:
            docker.run(["volume", "rm", "--force", volume])
