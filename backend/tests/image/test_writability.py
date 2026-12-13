"""/models and /config are writable by the dropped user, and files it writes are theirs.

Ownership is checked through a named volume: on macOS a bind mount shows every file
as the host user, so only a volume inside the Linux VM shows the real ids.
"""

from __future__ import annotations

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image


def test_models_and_config_are_writable(docker: Docker) -> None:
    completed = docker.foreground(
        env={"PUID": "1001", "PGID": "1002"},
        command=["sh", "-c", "touch /models/probe /config/probe && echo written"],
    )
    completed.check_returncode()
    assert completed.stdout.strip() == "written"


def test_a_file_in_models_is_owned_by_puid_pgid(docker: Docker) -> None:
    volume = docker.volume()
    written = docker.foreground(
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume: "/models"},
        command=["sh", "-c", "echo archive > /models/probe.txt"],
    )
    written.check_returncode()

    # Read as a non-root user, with the entrypoint replaced by stat itself, so
    # no entrypoint runs at all: what stat reports is what the writing run left
    # behind, chowned by nobody since.
    owner = docker.foreground(
        user="1000:1000",
        volumes={volume: "/models"},
        entrypoint="stat",
        command=["-c", "%u %g", "/models/probe.txt"],
    )
    owner.check_returncode()
    assert owner.stdout.split() == ["1001", "1002"]


def test_the_top_of_models_is_owned_by_puid_pgid_but_nothing_below_is_touched(
    docker: Docker,
) -> None:
    """Pre-existing content below /models keeps its owner; only the top is chowned.

    That is AGENTS.md rule 4: a finished archive must not change on its own.
    """
    volume = docker.volume()
    # A root run that only prepares the volume, then plant a file as another user.
    prepared = docker.foreground(volumes={volume: "/models"}, command=["true"])
    prepared.check_returncode()
    planted = docker.foreground(
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume: "/models"},
        command=[
            "sh",
            "-c",
            "mkdir -p /models/org--model && echo pinned > /models/org--model/file",
        ],
    )
    planted.check_returncode()

    # A second root start, as a different user entirely, re-chowns only the top.
    rerun = docker.foreground(
        env={"PUID": "2000", "PGID": "2000"}, volumes={volume: "/models"}, command=["true"]
    )
    rerun.check_returncode()

    # Read as a non-root user, with no entrypoint running at all (--entrypoint
    # stat): a root start would chown the top again before stat.
    top = docker.foreground(
        user="1000:1000",
        volumes={volume: "/models"},
        entrypoint="stat",
        command=["-c", "%u %g", "/models"],
    )
    top.check_returncode()
    assert top.stdout.split() == ["2000", "2000"]

    inside = docker.foreground(
        user="1000:1000",
        volumes={volume: "/models"},
        entrypoint="stat",
        command=["-c", "%u %g", "/models/org--model", "/models/org--model/file"],
    )
    inside.check_returncode()
    assert inside.stdout.split() == ["1001", "1002", "1001", "1002"]
