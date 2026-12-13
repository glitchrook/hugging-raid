"""Repository ids and their directory names in the archive (MILESTONES.md §3, D2).

`org/model-name` becomes `org--model-name`: "/" becomes "--". The mapping only
goes forward. Reading back is the manifest's job: the scanner learns a
directory's repository from its manifest, never from its name, because the
mapping is not injective (`a/b--c` and `a--b/c` both become `a--b--c`).
Whoever creates a model directory refuses a name that already belongs to a
manifest with a different `repo_id`.
"""

from __future__ import annotations

import re

SEPARATOR = "--"

#: One part of a repository id: letters, digits, dot, dash, underscore. A part may
#: not start with a dot, so a model directory can never become a dot-directory
#: that every scan ignores (AGENTS.md, rule 9). This is our path-safety check,
#: not the Hub's full rule book: the Hub itself rejects what it rejects when we
#: ask it to resolve the revision.
_PART_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
# A model directory name as this app writes it: no slash, no dot prefix, no
# traversal. The API layer and the worker share this guard, so a name that
# does not match is a 404, never a path into the archive.
_DIR_NAME_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


class InvalidRepoId(ValueError):
    """A repository id this app cannot turn into a safe directory name."""


class InvalidModelDirName(ValueError):
    """A name that cannot be a model directory under the archive root."""


def validate_model_dir_name(dir_name: str) -> str:
    """Check *dir_name* as one safe model directory name, and return it unchanged."""
    if not isinstance(dir_name, str) or _DIR_NAME_PATTERN.fullmatch(dir_name) is None:
        raise InvalidModelDirName(f"not a safe model directory name: {dir_name!r}")
    return dir_name


def validate_repo_id(repo_id: str) -> str:
    """Check *repo_id* as `org/name` or `user/name`, and return it unchanged."""
    if not isinstance(repo_id, str) or not repo_id:
        raise InvalidRepoId("a repository id is required")
    parts = repo_id.split("/")
    if len(parts) != 2:
        raise InvalidRepoId(
            f"a repository id is exactly one namespace and one name, as org/name: {repo_id!r}"
        )
    for part in parts:
        if not _PART_PATTERN.fullmatch(part):
            raise InvalidRepoId(
                f"{part!r} in {repo_id!r} may contain only letters, digits, dot, dash and "
                "underscore, and may not start with a dot or be empty"
            )
    return repo_id


def model_dir_name(repo_id: str) -> str:
    """The directory name for *repo_id* under the archive root."""
    return validate_repo_id(repo_id).replace("/", SEPARATOR)
