"""The running application: one port, /api/health, the UI, and a clean SIGTERM.

Also: no token value anywhere it must not be.
"""

from __future__ import annotations

import json

import pytest

from tests.image.conftest import CONTAINER_PORT, Docker

pytestmark = pytest.mark.image

# Built in code on purpose: obviously fake, never a real token, never in a fixture file.
# Shaped like a real token, hf_ followed by 34 letters and no underscore, so the
# redaction pattern matches it and the assertions below exercise the redaction.
FAKE_TOKEN = "hf_FAKE" + "n" * 30


def _start_serving(docker: Docker, *, env: dict[str, str] | None = None) -> tuple[str, int]:
    """Start the default command on a free loopback port and wait for /api/health.

    Every test that calls this is marked ``needs_local_daemon``: the port is published
    on the daemon's host.
    """
    port = docker.free_port()
    container = docker.detached(
        env=env,
        ports={port: CONTAINER_PORT},
    )
    health = docker.wait_for_health(port)
    assert health["status"] == "ok"
    assert isinstance(health.get("version"), str) and health["version"]
    return container, port


@pytest.mark.needs_local_daemon
def test_health_answers_and_the_ui_is_served_on_the_same_port(docker: Docker) -> None:
    _, port = _start_serving(docker)
    status, body, content_type = docker.http_get(port, "/")
    assert status == 200
    assert content_type == "text/html"
    assert "<html" in body.lower()


@pytest.mark.needs_local_daemon
def test_a_set_token_stays_out_of_the_health_answer(docker: Docker) -> None:
    _, port = _start_serving(docker, env={"HF_TOKEN": FAKE_TOKEN})
    _, body, _ = docker.http_get(port, "/api/health")
    assert FAKE_TOKEN not in body


@pytest.mark.needs_local_daemon
def test_sigterm_stops_the_container_promptly_and_cleanly(docker: Docker) -> None:
    container, _ = _start_serving(docker)
    duration, exit_code = docker.stop(container, timeout_seconds=10)
    # Prompt: back well before docker would send SIGKILL. Clean: not 128 + 9.
    assert duration < 9.0
    assert exit_code == 0


def test_no_hf_token_is_baked_into_the_image(docker: Docker) -> None:
    completed = docker.run(["image", "inspect", "--format", "{{json .Config.Env}}", docker.image])
    completed.check_returncode()
    env = json.loads(completed.stdout)
    assert all(not str(entry).startswith("HF_TOKEN=") for entry in env)
    # The static directory the application serves is where the contract says.
    assert any(str(entry).startswith("HFRAID_STATIC_DIR=/app/frontend") for entry in env)


def test_a_set_token_is_not_written_under_config_or_models(docker: Docker) -> None:
    completed = docker.foreground(
        env={"HF_TOKEN": FAKE_TOKEN},
        command=[
            "sh",
            "-c",
            "if grep -r -q hf_FAKE /config /models 2>/dev/null; "
            "then echo leaked; else echo clean; fi",
        ],
    )
    completed.check_returncode()
    assert completed.stdout.strip() == "clean"
