"""Shared fixtures and guards for the backend test suite.

AGENTS.md, rule 10, is enforced here instead of being trusted:

* a test that is not marked ``integration`` cannot open a connection to anything but loopback;
* a test marked ``integration`` is skipped unless ``HFRAID_INTEGRATION=1``.
* a test marked ``e2e`` is skipped unless ``HFRAID_E2E=1``; the test process stays offline.
* a test marked ``needs_non_root`` is skipped when the run is root: root ignores permission
  bits, and a CI job container runs as root. The image checks run as ``PUID:PGID``.
* a test marked ``needs_local_daemon`` is skipped when ``HFRAID_LOCAL_DAEMON=0``: it publishes
  a port or bind-mounts a path, and both need the Docker daemon on this machine. A CI job
  container reaches the host's daemon through its socket, and there neither is true.
"""

from __future__ import annotations

import os
import socket
from collections.abc import Iterator
from typing import Any

import pytest

pytest_plugins = ["pytester"]

INTEGRATION_FLAG = "HFRAID_INTEGRATION"
E2E_FLAG = "HFRAID_E2E"
LOCAL_DAEMON_VARIABLE = "HFRAID_LOCAL_DAEMON"
OFFLINE_MESSAGE = "unit tests are offline (AGENTS.md, rule 10)"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost", "0.0.0.0", "::", ""})


class NetworkBlocked(OSError):
    """A test tried to open a connection that leaves the machine.

    An ``OSError``, not a ``RuntimeError``: the standard library closes its socket when a
    connect fails this way, and an HTTP client reports it as an ordinary connection failure.
    """


#: Why a ``needs_non_root`` test is skipped when the run is root.
NON_ROOT_REASON = (
    "needs a non-root user: root ignores permission bits, so the refusal under test "
    "cannot be produced (a CI job container runs as root)"
)


#: Why a ``needs_local_daemon`` test is skipped when the daemon is not on this machine.
LOCAL_DAEMON_REASON = (
    "needs the Docker daemon on the machine running the tests: a published port answers "
    "on its loopback, and a bind mount is a path on its disk "
    f"({LOCAL_DAEMON_VARIABLE}=0: a job container that reaches the host's daemon "
    "through its socket)"
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Skip what this run cannot exercise, whatever command line asked for it.

    A ``needs_non_root`` test is skipped when the run is root, a ``needs_local_daemon``
    test when the daemon is not on this machine. Integration and e2e tests are skipped
    unless the owner opted in.
    """
    if os.geteuid() == 0:
        for item in items:
            if item.get_closest_marker("needs_non_root") is not None:
                item.add_marker(pytest.mark.skip(reason=NON_ROOT_REASON))
    if os.environ.get(LOCAL_DAEMON_VARIABLE) == "0":
        for item in items:
            if item.get_closest_marker("needs_local_daemon") is not None:
                item.add_marker(pytest.mark.skip(reason=LOCAL_DAEMON_REASON))
    if os.environ.get(INTEGRATION_FLAG) != "1":
        reason = f"integration test; set {INTEGRATION_FLAG}=1 to run it"
        for item in items:
            if item.get_closest_marker("integration") is not None:
                item.add_marker(pytest.mark.skip(reason=reason))
    if os.environ.get(E2E_FLAG) != "1":
        reason = f"e2e test; set {E2E_FLAG}=1 to run it"
        for item in items:
            if item.get_closest_marker("e2e") is not None:
                item.add_marker(pytest.mark.skip(reason=reason))


def _leaves_the_machine(family: socket.AddressFamily, address: object) -> bool:
    """True for an internet connection to a host that is not this machine."""
    if family not in (socket.AF_INET, socket.AF_INET6):
        return False
    if not isinstance(address, tuple) or not address:
        return True
    host = address[0]
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return not (isinstance(host, str) and host in _LOOPBACK_HOSTS)


@pytest.fixture(autouse=True)
def _offline(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Refuse, in every test that is not integration, any connection that leaves the machine."""
    if request.node.get_closest_marker("integration") is not None:
        yield
        return

    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def connect(self: socket.socket, address: Any) -> None:
        if _leaves_the_machine(self.family, address):
            raise NetworkBlocked(f"{OFFLINE_MESSAGE}: refused a connection to {address!r}")
        real_connect(self, address)

    def connect_ex(self: socket.socket, address: Any) -> int:
        if _leaves_the_machine(self.family, address):
            raise NetworkBlocked(f"{OFFLINE_MESSAGE}: refused a connection to {address!r}")
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    yield
