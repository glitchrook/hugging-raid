"""The M0 "Done when" that only a Linux host can show, through a bind mount.

A file the container writes into /models is owned by PUID:PGID as seen from
the host. On macOS, Docker Desktop shows every file of a bind mount as owned by
the host user, so the check there proves nothing; CI runs on Linux.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from tests.image.conftest import Docker

pytestmark = [
    pytest.mark.image,
    # The directory is bind-mounted from the test's own temporary directory, a path
    # that only a daemon on this machine can see.
    pytest.mark.needs_local_daemon,
    pytest.mark.skipif(
        sys.platform != "linux",
        reason="real ownership through a bind mount is visible only on Linux;"
        " Docker Desktop on macOS shows every file as the host user's",
    ),
]


def test_a_file_written_to_a_bind_mounted_models_dir_is_owned_by_puid_pgid(
    docker: Docker, tmp_path: Path
) -> None:
    models = tmp_path / "models"
    models.mkdir()

    completed = docker.foreground(
        env={"PUID": "1001", "PGID": "1002"},
        volumes={str(models): "/models"},
        command=["sh", "-c", "echo archive > /models/probe.txt"],
    )
    completed.check_returncode()

    stat = (models / "probe.txt").stat()
    assert (stat.st_uid, stat.st_gid) == (1001, 1002)
