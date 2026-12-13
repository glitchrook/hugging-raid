"""Ids at their edges: 65534, the largest accepted value, only PGID, umasks."""

from __future__ import annotations

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image


def test_uid_65534_the_nobody_id_runs(docker: Docker) -> None:
    container = docker.detached(env={"PUID": "65534", "PGID": "65534"}, command=["sleep", "60"])
    docker.wait_for_pid1(container, "sleep")
    status = docker.proc1_status(container)
    assert status["Uid"].split() == ["65534"] * 4
    assert status["Gid"].split() == ["65534"] * 4


def test_the_largest_accepted_id_runs(docker: Docker) -> None:
    container = docker.detached(
        env={"PUID": "2147483647", "PGID": "2147483647"}, command=["sleep", "60"]
    )
    docker.wait_for_pid1(container, "sleep")
    status = docker.proc1_status(container)
    assert status["Uid"].split() == ["2147483647"] * 4
    assert status["Gid"].split() == ["2147483647"] * 4


def test_only_pgid_set_gives_the_default_uid_with_that_gid(docker: Docker) -> None:
    container = docker.detached(env={"PGID": "1002"}, command=["sleep", "60"])
    docker.wait_for_pid1(container, "sleep")
    status = docker.proc1_status(container)
    assert status["Uid"].split() == ["1000"] * 4  # the documented default PUID
    assert status["Gid"].split() == ["1002"] * 4


@pytest.mark.parametrize(
    ("umask", "file_mode", "dir_mode"),
    [
        ("077", 0o600, 0o700),
        ("000", 0o666, 0o777),
        ("777", 0o000, 0o000),
    ],
)
def test_umask_extremes_give_the_expected_modes(
    docker: Docker, umask: str, file_mode: int, dir_mode: int
) -> None:
    completed = docker.foreground(
        env={"UMASK": umask},
        command=[
            "sh",
            "-c",
            "umask && touch /models/file && mkdir /models/dir"
            " && stat -c %a /models/file && stat -c %a /models/dir",
        ],
    )
    completed.check_returncode()
    printed = [int(line, 8) for line in completed.stdout.split()]
    assert printed[0] == int(umask, 8)
    assert printed[1:] == [file_mode, dir_mode]
