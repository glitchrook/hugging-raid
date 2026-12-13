"""Decision 3: writability is judged by doing, not by whether chown worked.

After the privilege drop:

* when the application user can really write into /models, the entrypoint
  prints no warning, even if chown or chmod on /models was refused;
* when it cannot write there, it prints exactly one clear warning and starts
  anyway;
* when it cannot write into /config, the container exits with one clear error
  and a non-zero code, before anything is started.

A filesystem that refuses chown is simulated with --cap-drop=CHOWN
--cap-drop=FOWNER; a share it cannot write, with a read-only volume.

Also here: what a start may not touch below /models and /config.
"""

from __future__ import annotations

import subprocess
import uuid

import pytest

from tests.image.conftest import CONTAINER_PORT, Docker

pytestmark = pytest.mark.image

STAT_PYTHON = (
    "import os, sys; st = os.stat(sys.argv[1]); print(st.st_uid, st.st_gid, st.st_mtime_ns)"
)


def _raw_name(kind: str) -> str:
    return f"hugging-raid-test-{kind}-{uuid.uuid4().hex[:12]}"


def _foreground_raw(
    docker: Docker,
    *,
    env: dict[str, str],
    volumes: dict[str, str],
    caps_dropped: bool = False,
    command: list[str],
) -> subprocess.CompletedProcess[str]:
    args = ["run", "--rm"]
    if caps_dropped:
        args += ["--cap-drop=CHOWN", "--cap-drop=FOWNER"]
    for key, value in env.items():
        args += ["-e", f"{key}={value}"]
    for source, target in volumes.items():
        args += ["-v", f"{source}:{target}"]
    args.append(docker.image)
    args += command
    return docker.run(args)


def test_a_read_only_models_share_warns_once_and_starts_anyway(docker: Docker) -> None:
    volume = docker.volume()
    completed = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume: "/models:ro"},
        command=["sh", "-c", "echo command-ran"],
    )

    assert completed.returncode == 0, completed.stderr  # it starts anyway
    warnings = [line for line in completed.stderr.splitlines() if "warning" in line]
    assert len(warnings) == 1, completed.stderr
    assert "/models" in warnings[0]
    assert completed.stdout.strip() == "command-ran"


@pytest.mark.needs_local_daemon
def test_a_read_only_models_share_still_serves(docker: Docker) -> None:
    volume = docker.volume()
    port = docker.free_port()
    name = _raw_name("ro-serve")
    started = docker.run(
        [
            "run",
            "--detach",
            "--name",
            name,
            "-e",
            "PUID=1001",
            "-e",
            "PGID=1002",
            "-v",
            f"{volume}:/models:ro",
            "-p",
            f"127.0.0.1:{port}:{CONTAINER_PORT}",
            docker.image,
        ]
    )
    try:
        started.check_returncode()
        health = docker.wait_for_health(port)
        assert health["status"] == "ok"
    finally:
        docker.run(["rm", "--force", name])


def test_a_config_that_cannot_be_written_exits_with_one_clear_error(docker: Docker) -> None:
    volume = docker.volume()
    completed = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume: "/config:ro"},
        command=["sh", "-c", "echo started-anything"],
    )

    assert completed.returncode != 0
    errors = [line for line in completed.stderr.splitlines() if "entrypoint" in line]
    assert len(errors) == 1, completed.stderr
    assert "/config" in errors[0]
    assert "started-anything" not in completed.stdout  # nothing was started


# Decision 3: chown and chmod are best effort. With CHOWN and FOWNER dropped
# they are refused outright, yet /config and /models are already owned by
# PUID:PGID and writable by it, so the start goes on without a word: what
# decides is the probe after the drop, not the refused chown.
def test_a_writable_config_survives_a_start_where_chown_is_refused(docker: Docker) -> None:
    volume_config = docker.volume()
    volume_models = docker.volume()
    # The prep run leaves an entry under /models, as it does under /config (the
    # entrypoint creates /config/home): Docker re-initialises an empty named
    # volume at every mount, resetting its root to the image's root:root, and
    # then the chown-less run below would rightly find /models unwritable.
    prep = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume_config: "/config", volume_models: "/models"},
        command=["sh", "-c", "mkdir /models/org--prepared"],
    )
    assert prep.returncode == 0, prep.stderr

    completed = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume_config: "/config", volume_models: "/models"},
        caps_dropped=True,
        command=["sh", "-c", "touch /config/probe /models/probe && echo all-writable"],
    )

    assert completed.returncode == 0, completed.stderr
    assert completed.stdout.strip() == "all-writable"
    assert "warning" not in completed.stderr, completed.stderr
    assert "cannot make" not in completed.stderr, completed.stderr


def test_a_symlink_in_config_to_a_model_file_leaves_the_target_alone(
    docker: Docker,
) -> None:
    volume_config = docker.volume()
    volume_models = docker.volume()
    planted = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume_config: "/config", volume_models: "/models"},
        command=[
            "sh",
            "-c",
            "mkdir -p /models/org--model && echo pinned > /models/org--model/file"
            " && ln -s /models/org--model/file /config/link",
        ],
    )
    assert planted.returncode == 0, planted.stderr

    def target_state() -> str:
        # Read with no entrypoint running at all (--entrypoint python), so no
        # start can chown anything before stat reports.
        reader = docker.foreground(
            user="1000:1000",
            volumes={volume_models: "/models"},
            entrypoint="python",
            command=["-c", STAT_PYTHON, "/models/org--model/file"],
        )
        reader.check_returncode()
        return reader.stdout.strip()

    before = target_state()

    restart = _foreground_raw(
        docker,
        env={"PUID": "2000", "PGID": "2000"},
        volumes={volume_config: "/config", volume_models: "/models"},
        command=["true"],
    )
    assert restart.returncode == 0, restart.stderr

    assert target_state() == before  # owner and mtime unchanged
    link = docker.foreground(
        user="1000:1000",
        volumes={volume_config: "/config"},
        entrypoint="python",
        command=["-c", "import os; print(os.readlink('/config/link'))"],
    )
    link.check_returncode()
    assert link.stdout.strip() == "/models/org--model/file"


def test_an_existing_models_subdirectory_keeps_owner_and_mtime_across_a_start(
    docker: Docker,
) -> None:
    volume_models = docker.volume()
    planted = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume_models: "/models"},
        command=[
            "sh",
            "-c",
            "mkdir -p /models/org--model && echo pinned > /models/org--model/file",
        ],
    )
    assert planted.returncode == 0, planted.stderr

    def state(path: str) -> str:
        # Read with no entrypoint running at all (--entrypoint python).
        reader = docker.foreground(
            user="1000:1000",
            volumes={volume_models: "/models"},
            entrypoint="python",
            command=["-c", STAT_PYTHON, path],
        )
        reader.check_returncode()
        return reader.stdout.strip()

    before_dir = state("/models/org--model")
    before_file = state("/models/org--model/file")

    restart = _foreground_raw(
        docker,
        env={"PUID": "2000", "PGID": "2000"},
        volumes={volume_models: "/models"},
        command=["true"],
    )
    assert restart.returncode == 0, restart.stderr

    assert state("/models/org--model") == before_dir
    assert state("/models/org--model/file") == before_file


def test_a_second_start_with_a_different_puid_warns_about_nothing(docker: Docker) -> None:
    volume_models = docker.volume()
    first = _foreground_raw(
        docker,
        env={"PUID": "1001", "PGID": "1002"},
        volumes={volume_models: "/models"},
        command=["true"],
    )
    assert first.returncode == 0, first.stderr

    second = _foreground_raw(
        docker,
        env={"PUID": "3000", "PGID": "3000"},
        volumes={volume_models: "/models"},
        command=["true"],
    )

    assert second.returncode == 0, second.stderr
    assert "warning" not in second.stderr, second.stderr
