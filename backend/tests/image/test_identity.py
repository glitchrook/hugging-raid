"""PID 1 after the entrypoint ran: identity, umask, and signal dispositions."""

from __future__ import annotations

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image


def test_pid1_runs_as_puid_pgid_with_no_supplementary_group(docker: Docker) -> None:
    container = docker.detached(env={"PUID": "1001", "PGID": "1002"}, command=["sleep", "60"])
    docker.wait_for_pid1(container, "sleep")
    status = docker.proc1_status(container)
    # Four ids: real, effective, saved, filesystem. All of them the dropped ones.
    assert status["Uid"].split() == ["1001"] * 4
    assert status["Gid"].split() == ["1002"] * 4
    assert status.get("Groups", "").split() == []


def test_pid1_umask_is_the_configured_one(docker: Docker) -> None:
    container = docker.detached(env={"UMASK": "0022"}, command=["sleep", "60"])
    docker.wait_for_pid1(container, "sleep")
    assert docker.proc1_status(container)["Umask"] == "0022"

    container = docker.detached(env={"UMASK": "002"}, command=["sleep", "60"])
    docker.wait_for_pid1(container, "sleep")
    assert docker.proc1_status(container)["Umask"] == "0002"


def test_umask_022_gives_files_644_and_directories_755(docker: Docker) -> None:
    completed = docker.foreground(
        command=[
            "sh",
            "-c",
            "umask && touch /models/file && mkdir /models/dir"
            " && stat -c %a /models/file && stat -c %a /models/dir",
        ]
    )
    completed.check_returncode()
    umask, file_mode, dir_mode = (int(line, 8) for line in completed.stdout.split())
    assert (umask, file_mode, dir_mode) == (0o022, 0o644, 0o755)


def test_umask_002_gives_files_664_and_directories_775(docker: Docker) -> None:
    completed = docker.foreground(
        env={"UMASK": "002"},
        command=[
            "sh",
            "-c",
            "umask && touch /models/file && mkdir /models/dir"
            " && stat -c %a /models/file && stat -c %a /models/dir",
        ],
    )
    completed.check_returncode()
    umask, file_mode, dir_mode = (int(line, 8) for line in completed.stdout.split())
    assert (umask, file_mode, dir_mode) == (0o002, 0o664, 0o775)


def test_pid1_signal_dispositions_are_the_defaults(docker: Docker) -> None:
    """The interpreter ignores SIGPIPE, SIGXFZ and SIGXFSZ, and an exec keeps that.

    sleep does not touch its own dispositions, so any of those signals still ignored
    by PID 1 would mean the entrypoint did not restore them.
    """
    container = docker.detached(command=["sleep", "60"])
    docker.wait_for_pid1(container, "sleep")
    numbers = docker.exec(
        container,
        [
            "python",
            "-c",
            "import signal; print(' '.join(str(getattr(signal, n)) for n in"
            " ('SIGPIPE', 'SIGXFZ', 'SIGXFSZ') if hasattr(signal, n)))",
        ],
    )
    numbers.check_returncode()
    restored = {int(value) for value in numbers.stdout.split()}
    assert restored, "the container found none of the signals the entrypoint restores"
    assert docker.proc1_ignored_signals(container) & restored == set()
