"""What git ignores in this repository, checked with git itself."""

import subprocess
from pathlib import Path

import pytest

REPOSITORY = Path(__file__).resolve().parents[2]

IGNORED = [
    ".claude/settings.local.json",
    ".venv/pyvenv.cfg",
    "frontend/node_modules/.package-lock.json",
    "frontend/dist/index.html",
    ".data/models/probe.txt",
    ".env",
]

NOT_IGNORED = [
    "backend/requirements.txt",
    "backend/requirements-dev.txt",
    "backend/openapi.json",
    "scripts/export_openapi.py",
    "frontend/package-lock.json",
    "frontend/src/api/schema.d.ts",
    ".env.example",
    "Makefile",
]


def _git_repository() -> bool:
    completed = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"],
        cwd=REPOSITORY,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    return completed.returncode == 0 and completed.stdout.strip() == "true"


pytestmark = pytest.mark.skipif(not _git_repository(), reason="not inside a git work tree")


def _check_ignore(path: str) -> bool:
    completed = subprocess.run(
        ["git", "check-ignore", "--quiet", path],
        cwd=REPOSITORY,
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert completed.returncode in (0, 1), completed.stderr
    return completed.returncode == 0


@pytest.mark.parametrize("path", IGNORED)
def test_is_ignored(path: str) -> None:
    assert _check_ignore(path), f"{path} should be ignored"


@pytest.mark.parametrize("path", NOT_IGNORED)
def test_is_not_ignored(path: str) -> None:
    assert not _check_ignore(path), f"{path} must stay trackable"
