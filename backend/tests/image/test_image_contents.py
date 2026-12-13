"""What the image contains: no .env, no stray packages, a working healthcheck."""

from __future__ import annotations

import time
import uuid
from pathlib import Path

import pytest

from tests.image.conftest import Docker

pytestmark = pytest.mark.image

REPOSITORY = Path(__file__).resolve().parents[3]

# Built in code on purpose: obviously fake, never a real token. No underscores.
FAKE_ENV_TOKEN = "hf_" + "E" * 34

#: pip and the application itself are in the venv but not in requirements.txt.
ALLOWED_BESIDES_REQUIREMENTS = {"pip", "hugging-raid"}


def test_a_dot_env_at_the_root_never_reaches_the_image(docker: Docker) -> None:
    env_file = REPOSITORY / ".env"
    if env_file.exists():
        pytest.skip("an .env file already exists at the repository root; not touching it")
    tag = f"hugging-raid-test-envscan-{uuid.uuid4().hex[:12]}"
    env_file.write_text(f"HF_TOKEN={FAKE_ENV_TOKEN}\n", encoding="utf-8")
    try:
        built = docker.run(["build", "--tag", tag, str(REPOSITORY)])
        built.check_returncode()

        # Nothing named .env anywhere in the image, and the fake value nowhere.
        scan = docker.run(
            [
                "run",
                "--rm",
                "--entrypoint",
                "sh",
                tag,
                "-c",
                "find / -name .env -not -path '/proc/*' -not -path '/sys/*'"
                " -not -path '/dev/*' 2>/dev/null;"
                "grep -r -l -F '" + FAKE_ENV_TOKEN + "' / "
                "--exclude-dir=proc --exclude-dir=sys --exclude-dir=dev 2>/dev/null;"
                "echo scan-done",
            ]
        )
        scan.check_returncode()
        output = [line for line in scan.stdout.splitlines() if line.strip() != "scan-done"]
        assert output == [], f"the image leaks: {output}"

        config = docker.run(["image", "inspect", "--format", "{{json .Config.Env}}", tag])
        config.check_returncode()
        assert FAKE_ENV_TOKEN not in config.stdout
    finally:
        env_file.unlink(missing_ok=True)
        docker.run(["image", "rm", "--force", tag])


def test_the_health_check_turns_healthy(docker: Docker) -> None:
    container = docker.detached()  # no ports needed: the check is internal

    deadline = time.monotonic() + 150.0
    status = ""
    while time.monotonic() < deadline:
        status = docker.inspect(container, "{{.State.Health.Status}}")
        if status == "healthy":
            break
        time.sleep(1.0)

    assert status == "healthy", f"health status stayed {status!r}"


def test_the_image_holds_no_python_package_outside_requirements_txt(
    docker: Docker,
) -> None:
    completed = docker.foreground(command=["pip", "list", "--format=freeze"])
    completed.check_returncode()

    pinned = {
        line.partition("==")[0].strip().lower().replace("_", "-")
        for line in (REPOSITORY / "backend" / "requirements.txt")
        .read_text(encoding="utf-8")
        .splitlines()
        if line.strip() and not line.startswith("#")
    }
    installed = {
        line.partition("==")[0].strip().lower().replace("_", "-")
        for line in completed.stdout.splitlines()
        if "==" in line
    }

    assert pinned, "requirements.txt was not read"
    extra = installed - pinned - ALLOWED_BESIDES_REQUIREMENTS
    assert extra == set(), f"packages in the image but not in requirements.txt: {extra}"
