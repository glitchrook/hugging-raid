"""The Makefile rules the documentation says it has.

The backend half of `make test`, the `test-backend` target, must never select
an integration or an image test, and `make test-integration` without the
opt-in must fail with its message. The generated-client targets must do what
AGENTS.md promises: export the schema, generate the client from it, and fail
when either artifact is not what is committed.
"""

import os
import subprocess
from pathlib import Path

REPOSITORY = Path(__file__).resolve().parents[2]

GENERATED_CLIENT_PATHS = ("backend/openapi.json", "frontend/src/api/schema.d.ts")


def test_test_integration_refuses_without_the_opt_in() -> None:
    environment = {key: value for key, value in os.environ.items() if key != "HFRAID_INTEGRATION"}

    completed = subprocess.run(
        ["make", "test-integration"],
        cwd=REPOSITORY,
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert completed.returncode != 0
    assert "Refusing: set HFRAID_INTEGRATION=1 to run it." in completed.stdout


def test_make_test_backend_never_selects_integration_or_image_tests() -> None:
    completed = subprocess.run(
        ["make", "test-backend", "PYTEST_ARGS=--collect-only --quiet"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    output = completed.stdout
    assert "tests/image/" not in output
    # The marker filter is active: the image tests are deselected, not
    # silently uncollected.
    assert "deselected" in output

    # And the configuration the target relies on excludes the three markers.
    addopts = _pytest_addopts()
    assert "-m 'not integration and not image and not e2e'" in addopts, addopts


def _pytest_addopts() -> str:
    import tomllib

    pyproject = REPOSITORY / "backend" / "pyproject.toml"
    with pyproject.open("rb") as stream:
        loaded = tomllib.load(stream)
    return str(loaded["tool"]["pytest"]["ini_options"]["addopts"])


def test_make_help_lists_the_generated_client_targets() -> None:
    completed = subprocess.run(
        ["make", "help"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    for target, description in (
        ("openapi", "Export the backend's OpenAPI schema to backend/openapi.json"),
        ("client", "Export the schema and generate the typed frontend API client"),
        (
            "client-check",
            "Fail when the exported schema or generated client is not what is committed",
        ),
    ):
        assert f"{target}" in completed.stdout
        assert description in completed.stdout


def test_client_check_regenerates_and_then_diffs_both_generated_files() -> None:
    # A dry run: the test must not regenerate files while another agent works.
    completed = subprocess.run(
        ["make", "--dry-run", "client-check"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )

    assert completed.returncode == 0, completed.stdout + completed.stderr
    commands = completed.stdout.splitlines()
    # The pipeline in order: export the schema, generate the client, then refuse
    # a difference in either generated file.
    assert any("scripts/export_openapi.py" in command for command in commands)
    assert any("npm run gen:api" in command for command in commands)
    diff_commands = [command for command in commands if "git diff --exit-code" in command]
    assert diff_commands, commands
    assert all(path in diff_commands[0] for path in GENERATED_CLIENT_PATHS)
