"""Repository rules that belong to more than one module.

AGENTS.md, rule 6: talk to the Hub only through ``huggingface_hub``, and only
from ``hugging_raid/hub/``. A module under that package may import it; no
other module of the application may.
"""

import ast
from pathlib import Path

import hugging_raid

FORBIDDEN = "huggingface_hub"
HUB_PACKAGE = "hub"


def _imports_of(module: Path) -> set[str]:
    tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            found.add(node.module.split(".")[0])
    return found


def _violations(package: Path) -> dict[Path, set[str]]:
    """Map every module outside ``hub/`` that imports the Hub library to its imports."""
    return {
        module.relative_to(package.parent): imports
        for module in sorted(package.rglob("*.py"))
        for imports in [_imports_of(module)]
        if FORBIDDEN in imports and module.relative_to(package).parts[0] != HUB_PACKAGE
    }


def test_only_modules_under_hub_import_the_hub() -> None:
    package = Path(hugging_raid.__file__).resolve().parent

    assert _violations(package) == {}


def test_the_rule_tells_hub_modules_and_the_rest_apart(tmp_path: Path) -> None:
    package = tmp_path / "hugging_raid"
    hub = package / HUB_PACKAGE
    hub.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (hub / "__init__.py").write_text("", encoding="utf-8")
    (hub / "client.py").write_text(f"import {FORBIDDEN}\n", encoding="utf-8")
    (package / "archive.py").write_text(f"import {FORBIDDEN}\n", encoding="utf-8")

    violations = _violations(package)

    # The module under hub/ is allowed; the one outside it is the offender.
    assert set(violations) == {package.relative_to(tmp_path) / "archive.py"}
    assert violations[package.relative_to(tmp_path) / "archive.py"] == {FORBIDDEN}
