"""HF_HOME is /config/hf in the image (D12), creatable by the application user.

The library reads HF_HOME at import time and keeps its Xet scratch there, so
the variable must come from the image itself, must never point into the
archive, and the directory must not exist in the image: the application user
creates it after the entrypoint has dropped privileges, the same way it
creates /config/home.
"""

from __future__ import annotations

import json

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image

EXPECTED_HF_HOME = "/config/hf"


def test_the_image_sets_hf_home_to_config_hf_and_nothing_under_models(docker: Docker) -> None:
    completed = docker.run(["image", "inspect", "--format", "{{json .Config.Env}}", docker.image])
    completed.check_returncode()
    entries = [str(entry) for entry in json.loads(completed.stdout)]
    values = [entry.split("=", 1)[1] for entry in entries if entry.startswith("HF_HOME=")]

    # Exactly one HF_HOME, the D12 path, and nothing that lands in the archive.
    assert len(values) == 1, f"expected exactly one HF_HOME in the image env: {entries}"
    assert values[0] == EXPECTED_HF_HOME
    assert not values[0].startswith("/models")


def test_hf_home_is_not_baked_into_the_image(docker: Docker) -> None:
    """No /config/hf in the image: the application user creates it at run time."""
    completed = docker.foreground(
        entrypoint="sh",
        command=["-c", "test -e /config/hf && echo exists || echo absent"],
    )
    completed.check_returncode()
    assert completed.stdout.strip() == "absent"


def test_the_application_user_can_create_hf_home_after_a_normal_start(docker: Docker) -> None:
    """A normal start, then mkdir as the dropped user; the directory is theirs."""
    completed = docker.foreground(
        env={"PUID": "1001", "PGID": "1002"},
        command=[
            "sh",
            "-c",
            'printf "%s\\n" "$HF_HOME"; mkdir -p "$HF_HOME" && stat -c "%u %g" "$HF_HOME"',
        ],
    )
    completed.check_returncode()
    lines = completed.stdout.strip().splitlines()

    # The variable the exec'd command sees is the image's own, and the directory
    # it created is owned by PUID:PGID, not by root.
    assert lines[0] == EXPECTED_HF_HOME
    assert lines[1].split() == ["1001", "1002"]
