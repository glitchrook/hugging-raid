"""The published port, and what `docker compose config` renders."""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
from pathlib import Path

import pytest

from tests.image.conftest import CONTAINER_PORT, Docker

pytestmark = pytest.mark.image

REPOSITORY = Path(__file__).resolve().parents[3]


def _port_answers(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.5)
        return probe.connect_ex(("127.0.0.1", port)) == 0


@pytest.mark.needs_local_daemon
def test_the_container_answers_on_the_published_port_and_not_on_8080(
    docker: Docker,
) -> None:
    if _port_answers(8080):
        pytest.skip("something else already listens on 8080; cannot prove absence")

    other_port = docker.free_port()
    docker.detached(ports={other_port: CONTAINER_PORT})
    health = docker.wait_for_health(other_port)
    assert health["status"] == "ok"

    assert not _port_answers(8080), "the container must not also answer on 8080"


def _compose_is_available() -> bool:
    if shutil.which("docker") is None:
        return False
    completed = subprocess.run(
        ["docker", "compose", "version"],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return completed.returncode == 0


@pytest.mark.skipif(not _compose_is_available(), reason="docker compose is not available")
def test_compose_config_renders_the_environment_exactly() -> None:
    environment = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {"PUID", "PGID", "UMASK", "HFRAID_PORT", "HF_TOKEN", "HFRAID_DOWNLOAD_WORKERS", "TZ"}
    }
    environment.update(
        {
            "PUID": "1011",
            "PGID": "1012",
            "UMASK": "052",
            "HFRAID_PORT": "18099",
            "HFRAID_DOWNLOAD_WORKERS": "8",
            # Passed like the owner's `.env` would: what the machine happens
            # to have in its own environment must not reach this rendering.
            "TZ": "Pacific/Auckland",
        }
    )

    completed = subprocess.run(
        ["docker", "compose", "config"],
        cwd=REPOSITORY,
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr
    rendered = completed.stdout

    assert 'PUID: "1011"' in rendered
    assert 'PGID: "1012"' in rendered
    assert 'UMASK: "052"' in rendered
    assert 'published: "18099"' in rendered
    assert f"target: {CONTAINER_PORT}" in rendered
    # HF_TOKEN unset renders as an empty value, never as a stray default.
    assert 'HF_TOKEN: ""' in rendered
    assert 'HFRAID_DOWNLOAD_WORKERS: "8"' in rendered
    # Compose quotes a value only when it must (a number, to keep it a
    # string): a zone name is printed bare.
    assert "TZ: Pacific/Auckland" in rendered, rendered
    # Unraid does not pass its own TZ: with nothing set, the compose default
    # names a real zone rather than the container's UTC.
    compose = (REPOSITORY / "docker-compose.yml").read_text(encoding="utf-8")
    assert 'TZ: "${TZ:-Europe/Amsterdam}"' in compose
