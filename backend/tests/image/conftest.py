"""Shared helpers for the image tests.

These tests run only through ``make test-image`` (the ``image`` marker), which
builds the image first. They drive the Docker command line through subprocess:
no client library, and every command reads like the one an owner would type.

Every container and volume is named ``hugging-raid-test-*`` and removed when the
test ends, whatever the test did. Nothing else in Docker is touched.

Most checks work against any daemon. Eight publish a port and wait for it, or
bind-mount a path of this machine; they are marked ``needs_local_daemon``, because
both need the daemon to be on the machine the tests run on. A CI job container
that reaches the host's daemon through its socket sets ``HFRAID_LOCAL_DAEMON=0``,
and ``tests/conftest.py`` skips them there.
"""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest

HERE = Path(__file__).parent
IMAGE_VARIABLE = "HFRAID_IMAGE"
DEFAULT_IMAGE = "hugging-raid:dev"
CONTAINER_PORT = 8080
NAME_PREFIX = "hugging-raid-test-"
RUN_TIMEOUT = 180.0


def image_name() -> str:
    """The image under test: HFRAID_IMAGE, hugging-raid:dev by default (as the Makefile)."""
    return os.environ.get(IMAGE_VARIABLE, DEFAULT_IMAGE)


def _docker_cli(
    args: Sequence[str], *, timeout: float, check: bool
) -> subprocess.CompletedProcess[str]:
    completed = subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if check and completed.returncode != 0:
        raise AssertionError(
            f"docker {' '.join(args)} failed with {completed.returncode}:\n"
            f"stdout: {completed.stdout}\nstderr: {completed.stderr}"
        )
    return completed


def docker_is_usable() -> bool:
    """True when the docker CLI exists and the daemon answers."""
    if shutil.which("docker") is None:
        return False
    try:
        return _docker_cli(["info"], timeout=30, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def image_is_built(name: str) -> bool:
    try:
        return _docker_cli(["image", "inspect", name], timeout=30, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip the tests in this folder when Docker or the image is not there.

    The hook receives every item of the session, not only this folder's, so the
    marker is applied only to items collected from under this conftest.
    """
    ours = [item for item in items if Path(str(item.path)).is_relative_to(HERE)]
    if not ours:
        return
    if not docker_is_usable():
        reason = "Docker is not available; these tests need the daemon"
    elif not image_is_built(image_name()):
        reason = f"image {image_name()} is not built; run: make build"
    else:
        return
    for item in ours:
        item.add_marker(pytest.mark.skip(reason=reason))


def _new_name(kind: str) -> str:
    return f"{NAME_PREFIX}{kind}-{uuid.uuid4().hex[:12]}"


class Docker:
    """The small API the image tests need. Removes what it created."""

    def __init__(self, image: str) -> None:
        self.image = image
        self._containers: list[str] = []
        self._volumes: list[str] = []

    # -- plumbing ----------------------------------------------------------

    def run(
        self, args: Sequence[str], *, timeout: float = RUN_TIMEOUT
    ) -> subprocess.CompletedProcess[str]:
        return _docker_cli(args, timeout=timeout, check=False)

    def volume(self) -> str:
        """A fresh named volume, for checks that must see real uids (no bind mounts)."""
        name = _new_name("vol")
        self.run(["volume", "create", name]).check_returncode()
        self._volumes.append(name)
        return name

    def foreground(
        self,
        *,
        env: Mapping[str, str] | None = None,
        user: str | None = None,
        volumes: Mapping[str, str] | None = None,
        entrypoint: str | None = None,
        command: Sequence[str],
        timeout: float = RUN_TIMEOUT,
    ) -> subprocess.CompletedProcess[str]:
        """docker run --rm ...: start, wait, return output and the exit code.

        *entrypoint* replaces the image's entrypoint, for reads that must run
        without ours at all: no chown, no writability check, no drop.
        """
        args = [
            "run",
            "--rm",
            *_env_flags(env),
            *_user_flags(user),
            *_volume_flags(volumes),
            *_entrypoint_flags(entrypoint),
            self.image,
            *command,
        ]
        return self.run(args, timeout=timeout)

    def detached(
        self,
        *,
        env: Mapping[str, str] | None = None,
        user: str | None = None,
        volumes: Mapping[str, str] | None = None,
        ports: Mapping[int, int] | None = None,
        command: Sequence[str] | None = None,
    ) -> str:
        """docker run -d ...: start and return the container name."""
        name = _new_name("ctr")
        args = [
            "run",
            "--detach",
            "--name",
            name,
            *_env_flags(env),
            *_user_flags(user),
            *_volume_flags(volumes),
            *_port_flags(ports),
            self.image,
            *(command if command is not None else []),
        ]
        self.run(args).check_returncode()
        self._containers.append(name)
        return name

    def exec(self, container: str, command: Sequence[str]) -> subprocess.CompletedProcess[str]:
        return self.run(["exec", container, *command])

    # -- what the tests actually look at ------------------------------------

    def proc1_status(self, container: str) -> dict[str, str]:
        """The /proc/1/status of *container*, as a dict of field name to raw value.

        Uid and Gid come as four tab-separated ids; Groups may be an empty line or
        missing entirely; Umask appears on kernels 4.7 and newer.
        """
        completed = self.exec(container, ["cat", "/proc/1/status"])
        completed.check_returncode()
        status: dict[str, str] = {}
        for line in completed.stdout.splitlines():
            name, sep, value = line.partition(":")
            if sep:
                status[name] = value.strip()
        return status

    def proc1_ignored_signals(self, container: str) -> set[int]:
        """The signals PID 1 has set to SIG_IGN, read from /proc/1/status (SigIgn)."""
        raw = self.proc1_status(container)["SigIgn"]
        return _signals_from_mask(int(raw, 16))

    def inspect(self, container: str, go_template: str) -> str:
        completed = self.run(["inspect", "--format", go_template, container])
        completed.check_returncode()
        return completed.stdout.strip()

    def wait_for_pid1(
        self, container: str, process_name: str, *, timeout_seconds: float = 30.0
    ) -> None:
        """Wait until PID 1 is *process_name*: the exec'd command, not the entrypoint.

        ``docker run -d`` returns before the entrypoint has dropped privileges and
        exec'd, so reading /proc/1 too early shows the still-root entrypoint itself.
        """
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if self.proc1_status(container).get("Name") == process_name:
                return
            time.sleep(0.1)
        raise AssertionError(
            f"PID 1 of {container} did not become {process_name!r} within {timeout_seconds}s"
        )

    def stop(self, container: str, *, timeout_seconds: int) -> tuple[float, int]:
        """docker stop -t N; returns how long it took and the container's exit code.

        ``-t`` and not ``--timeout``: the long name is newer than this machine's CLI.
        """
        started = time.monotonic()
        self.run(["stop", "-t", str(timeout_seconds), container]).check_returncode()
        duration = time.monotonic() - started
        for _ in range(30):
            state = self.run(["inspect", "--format", "{{.State.Running}}", container])
            if state.stdout.strip() == "false":
                break
            time.sleep(0.2)
        code = int(self.inspect(container, "{{.State.ExitCode}}"))
        return duration, code

    def wait_for_health(self, port: int, *, timeout_seconds: float = 90.0) -> dict[str, Any]:
        """Poll http://127.0.0.1:<port>/api/health until it answers 200; return the body."""
        url = f"http://127.0.0.1:{port}/api/health"
        deadline = time.monotonic() + timeout_seconds
        last_error: Exception | None = None
        while time.monotonic() < deadline:
            try:
                with urllib.request.urlopen(url, timeout=3) as response:
                    body = json.loads(response.read().decode("utf-8"))
                if response.status == 200:
                    if not isinstance(body, dict):
                        raise AssertionError(f"{url} did not return a JSON object: {body!r}")
                    return body
            except (
                urllib.error.URLError,
                urllib.error.HTTPError,
                OSError,
                json.JSONDecodeError,
            ) as exc:
                last_error = exc
            time.sleep(0.5)
        raise AssertionError(
            f"{url} did not answer within {timeout_seconds}s: {last_error}. A published port "
            "answers on the daemon's host: where the daemon is not on this machine, the test "
            "needs the marker needs_local_daemon (tests/conftest.py)"
        )

    def http_get(self, port: int, path: str) -> tuple[int, str, str]:
        """One GET, for checks after wait_for_health; returns status, body, content type."""
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as response:
            return (
                response.status,
                response.read().decode("utf-8"),
                response.headers.get_content_type(),
            )

    def free_port(self) -> int:
        """A host port that was free a moment ago, bound on loopback only."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    # -- teardown -------------------------------------------------------------

    def cleanup(self) -> None:
        for container in self._containers:
            self.run(["rm", "--force", container])
        for volume in self._volumes:
            self.run(["volume", "rm", "--force", volume])


def _signals_from_mask(mask: int) -> set[int]:
    """Signal number n is ignored when bit (n - 1) of the /proc status mask is set."""
    return {bit + 1 for bit in range(mask.bit_length()) if mask & (1 << bit)}


def _env_flags(env: Mapping[str, str] | None) -> list[str]:
    if env is None:
        return []
    flags: list[str] = []
    for key, value in env.items():
        flags.extend(("-e", f"{key}={value}"))
    return flags


def _user_flags(user: str | None) -> list[str]:
    return ["--user", user] if user is not None else []


def _entrypoint_flags(entrypoint: str | None) -> list[str]:
    return ["--entrypoint", entrypoint] if entrypoint is not None else []


def _volume_flags(volumes: Mapping[str, str] | None) -> list[str]:
    if volumes is None:
        return []
    return [f for source, target in volumes.items() for f in ("-v", f"{source}:{target}")]


def _port_flags(ports: Mapping[int, int] | None) -> list[str]:
    if ports is None:
        return []
    return [f for host, container in ports.items() for f in ("-p", f"127.0.0.1:{host}:{container}")]


@pytest.fixture
def docker() -> Iterator[Docker]:
    """A Docker helper bound to the image under test, cleaned up after the test."""
    helper = Docker(image_name())
    try:
        yield helper
    finally:
        helper.cleanup()
