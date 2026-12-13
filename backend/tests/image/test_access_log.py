"""Decision 2: the container keeps uvicorn's access log, on stderr, redacted.

The access lines must reach the container's stderr through the one configured
handler, in the application's log format, with anything shaped like a Hub token
replaced by [REDACTED]. Nothing reaches stdout.

The entrypoint starts uvicorn with the access log on, on purpose: the
application's logging setup points uvicorn's loggers at its one redacting
handler on stderr, so the flag uvicorn would understand is simply not passed.
"""

from __future__ import annotations

import re

import pytest

from tests.image.conftest import CONTAINER_PORT, Docker

# Both publish a port and wait for it: the daemon must be on this machine.
pytestmark = [pytest.mark.image, pytest.mark.needs_local_daemon]

# Built in code on purpose: obviously fake, never a real token. No underscores:
# the library's tokens are hf_ followed by letters and digits.
FAKE_TOKEN = "hf_" + "F" * 34

ACCESS_LINE = re.compile(
    r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3} INFO uvicorn\.access: .+GET /api/health .+$",
    re.MULTILINE,
)


def _logs(docker: Docker, container: str) -> tuple[str, str]:
    completed = docker.run(["logs", container])
    completed.check_returncode()
    return completed.stdout, completed.stderr


def test_the_access_log_reaches_stderr_in_the_application_format(docker: Docker) -> None:
    port = docker.free_port()
    container = docker.detached(ports={port: CONTAINER_PORT})
    docker.wait_for_health(port)

    stdout, stderr = _logs(docker, container)

    assert ACCESS_LINE.search(stderr), f"no access line on stderr:\n{stderr}"
    assert stdout == "", "nothing may reach the container's stdout"


def test_a_token_in_a_requested_path_never_appears_in_clear(docker: Docker) -> None:
    port = docker.free_port()
    container = docker.detached(ports={port: CONTAINER_PORT})
    docker.wait_for_health(port)

    status, _, _ = docker.http_get(port, f"/models?token={FAKE_TOKEN}")
    assert status in (200, 404)

    stdout, stderr = _logs(docker, container)
    assert FAKE_TOKEN not in stdout
    assert FAKE_TOKEN not in stderr
    assert "[REDACTED]" in stderr, f"the access line should carry the redaction:\n{stderr}"
