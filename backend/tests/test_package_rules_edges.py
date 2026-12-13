"""Pins, versions and the wheel: the packaging rules of AGENTS.md and MILESTONES.md.

What is already covered elsewhere (test_package_rules.py): no application module
imports huggingface_hub. See the report for how that compares with rule 6.
The frontend's generated-client packages follow the same idea: the ranges are
declared in package.json, and the lockfile is the real result of npm installing
them.
"""

import json
import re
import subprocess
import sys
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import pytest

BACKEND = Path(__file__).resolve().parents[1]
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"
REQUIREMENTS_RUNTIME = BACKEND / "requirements.txt"
REQUIREMENTS_DEV = BACKEND / "requirements-dev.txt"
PYPROJECT = BACKEND / "pyproject.toml"
PACKAGE_JSON = FRONTEND / "package.json"
PACKAGE_LOCK = FRONTEND / "package-lock.json"

EXACT_PIN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*==[A-Za-z0-9.+_-]+$")


def _pins(path: Path) -> dict[str, str]:
    pins: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        assert EXACT_PIN.match(line), f"{path.name}: not an exact pin: {line}"
        name, _, pinned = line.partition("==")
        pins[name.lower().replace("_", "-")] = pinned
    return pins


def _json(path: Path) -> Any:
    with path.open(encoding="utf-8") as stream:
        return json.load(stream)


def test_every_runtime_line_is_an_exact_pin() -> None:
    assert _pins(REQUIREMENTS_RUNTIME)  # and it is not empty


def test_every_dev_line_is_an_exact_pin() -> None:
    assert _pins(REQUIREMENTS_DEV)


def test_the_runtime_pins_are_part_of_the_dev_pins() -> None:
    runtime = _pins(REQUIREMENTS_RUNTIME)
    dev = _pins(REQUIREMENTS_DEV)

    for name, pinned in runtime.items():
        assert dev.get(name) == pinned, name


def test_the_installed_versions_are_the_dev_pins() -> None:
    for name, pinned in _pins(REQUIREMENTS_DEV).items():
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = "NOT INSTALLED"
        assert installed == pinned, f"{name}: installed {installed}, pinned {pinned}"


def test_huggingface_hub_is_pinned_exactly_in_pyproject() -> None:
    with PYPROJECT.open("rb") as stream:
        pyproject = tomllib.load(stream)

    dependencies: list[str] = pyproject["project"]["dependencies"]
    pins = [line for line in dependencies if line.startswith("huggingface_hub")]
    assert pins == ["huggingface_hub==2.4.0"], pins
    assert version("huggingface_hub") == "2.4.0"


def test_the_frontend_declares_the_generated_client_toolchain() -> None:
    package = _json(PACKAGE_JSON)

    # The npm script `make client` runs: generate the typed client from the
    # backend's exported OpenAPI schema.
    assert package["scripts"]["gen:api"] == (
        "openapi-typescript ../backend/openapi.json -o src/api/schema.d.ts"
    )
    # The same caret-range style as every other frontend dependency.
    assert package["dependencies"]["openapi-fetch"].startswith("^")
    assert package["devDependencies"]["openapi-typescript"].startswith("^")


def test_the_lockfile_is_the_result_of_installing_the_client_toolchain() -> None:
    package = _json(PACKAGE_JSON)
    lock = _json(PACKAGE_LOCK)
    locked = lock["packages"]
    root = locked[""]
    root_ranges = {**(root.get("dependencies") or {}), **(root.get("devDependencies") or {})}

    declared = {
        "openapi-fetch": package["dependencies"]["openapi-fetch"],
        "openapi-typescript": package["devDependencies"]["openapi-typescript"],
    }
    for name, range_ in declared.items():
        # The root of the lock records the same range as package.json …
        assert root_ranges[name] == range_, name
        # … and npm resolved and recorded a real version for it.
        entry = locked[f"node_modules/{name}"]
        assert isinstance(entry["version"], str) and entry["version"], name


def test_the_package_version_is_the_pyproject_version() -> None:
    with PYPROJECT.open("rb") as stream:
        pyproject = tomllib.load(stream)

    import hugging_raid

    assert hugging_raid.__version__ == pyproject["project"]["version"]


def _hatchling_is_installed() -> bool:
    try:
        version("hatchling")
    except PackageNotFoundError:
        return False
    return True


@pytest.mark.skipif(not _hatchling_is_installed(), reason="hatchling is not in the dev pins")
def test_a_wheel_from_the_tree_has_py_typed_and_no_tests(tmp_path: Path) -> None:
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "pip",
            "wheel",
            "--no-deps",
            "--no-build-isolation",
            "--wheel-dir",
            str(tmp_path),
            str(BACKEND),
        ],
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert completed.returncode == 0, completed.stderr

    wheels = list(tmp_path.glob("*.whl"))
    assert len(wheels) == 1
    import zipfile

    with zipfile.ZipFile(wheels[0]) as wheel:
        names = wheel.namelist()
    assert "hugging_raid/py.typed" in names
    assert not [name for name in names if name.startswith("tests") or "/tests/" in name]
