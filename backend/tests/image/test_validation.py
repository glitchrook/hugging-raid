"""Invalid PUID, PGID or UMASK end the container before anything starts."""

from __future__ import annotations

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("PUID", "abc"),
        ("PUID", "1000.5"),
        ("PUID", "-5"),
        ("PUID", str(2**31)),
        ("PUID", "0"),
        ("PGID", "abc"),
        ("PGID", "0"),
        ("UMASK", "8"),
        ("UMASK", "1777"),
        ("UMASK", "banana"),
    ],
)
def test_an_invalid_value_is_refused_with_a_clear_message(
    docker: Docker, name: str, value: str
) -> None:
    completed = docker.foreground(env={name: value}, command=["true"])
    assert completed.returncode != 0
    assert "hugging-raid entrypoint:" in completed.stderr
    assert name in completed.stderr


def test_zero_is_refused_as_root_by_name(docker: Docker) -> None:
    completed = docker.foreground(env={"PUID": "0"}, command=["true"])
    assert completed.returncode == 2
    assert "PUID=0 means root" in completed.stderr


def test_a_valid_environment_does_not_fail_validation(docker: Docker) -> None:
    """The same run with valid values reaches the command instead of exiting."""
    completed = docker.foreground(
        env={"PUID": "1001", "PGID": "1001", "UMASK": "022"}, command=["true"]
    )
    assert completed.returncode == 0
    assert "entrypoint" not in completed.stderr
