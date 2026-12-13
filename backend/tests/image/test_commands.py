"""Arguments after the image name replace the command; a non-root start works."""

from __future__ import annotations

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image


def test_a_shell_replaces_the_default_command_and_runs_as_puid_pgid(docker: Docker) -> None:
    completed = docker.foreground(command=["sh", "-c", "id -u; id -g; umask"])
    completed.check_returncode()
    uid, gid, umask = completed.stdout.split()
    assert (uid, gid, umask) == ("1000", "1000", "0022")


def test_the_shell_sees_the_configured_ids(docker: Docker) -> None:
    completed = docker.foreground(
        env={"PUID": "1001", "PGID": "1002"}, command=["sh", "-c", "id -u; id -g"]
    )
    completed.check_returncode()
    assert completed.stdout.split() == ["1001", "1002"]


def test_running_as_an_already_non_root_user_applies_the_umask_and_execs(docker: Docker) -> None:
    """A --user start is judged like any other: it needs a /config it can write.

    The image's own /config is root-owned, so the volume is prepared by a root
    start first (the next test shows that in detail).
    """
    volume = docker.volume()
    prepared = docker.foreground(volumes={volume: "/config"}, command=["true"])
    prepared.check_returncode()

    completed = docker.foreground(
        user="1000:1000",
        volumes={volume: "/config"},
        command=["sh", "-c", 'id -u; id -g; umask; test -w "$HOME" && echo home-writable'],
    )
    completed.check_returncode()
    assert completed.stdout.split() == ["1000", "1000", "0022", "home-writable"]


def test_a_non_root_start_gets_a_writable_home_on_config(docker: Docker) -> None:
    """After a root start has prepared /config, a --user start reuses /config/home.

    A named volume, not a bind mount: the first run must chown it, which only the
    root path can do.
    """
    volume = docker.volume()
    prepared = docker.foreground(volumes={volume: "/config"}, command=["true"])
    prepared.check_returncode()

    completed = docker.foreground(
        user="1000:1000",
        volumes={volume: "/config"},
        command=["sh", "-c", 'printf \'%s\\n\' "$HOME"; test -w "$HOME" && echo writable'],
    )
    completed.check_returncode()
    assert completed.stdout.split() == ["/config/home", "writable"]


def test_a_mismatched_puid_is_reported_and_ignored_on_a_non_root_start(docker: Docker) -> None:
    """The note is printed on a --user start, which still needs a writable /config."""
    volume = docker.volume()
    prepared = docker.foreground(volumes={volume: "/config"}, command=["true"])
    prepared.check_returncode()

    completed = docker.foreground(
        user="1000:1000",
        env={"PUID": "1500"},
        volumes={volume: "/config"},
        command=["sh", "-c", "id -u"],
    )
    completed.check_returncode()
    assert completed.stdout.strip() == "1000"
    assert "PUID=1500 is ignored" in completed.stderr
