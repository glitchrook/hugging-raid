"""The library as a directory scan: models come from manifests only.

MILESTONES.md section 3 is the contract here. Every directory under the
archive root is one entry; its state is decided by two files and nothing
else:

* a readable manifest means ``complete`` (AGENTS.md, rule 2: the manifest is
  the source of truth, and unreadable means absent);
* otherwise, a job state with status ``in_progress`` means ``in_progress``;
* anything else is ``incomplete``.

Dot-directories are ignored (AGENTS.md, rule 9), and a symlinked entry is
never followed (rule 1): it is skipped and reported, so the owner can see
that something under the archive root is not a real model directory.

The repository id of an entry comes only from its manifest or its job state,
never from the directory name: the name mapping is not injective
(``archive/paths.py``).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from hugging_raid.archive.manifest import Manifest, read_manifest
from hugging_raid.jobs.state import JOB_STATE_SUFFIX, jobs_dir, read_job_state

#: The state of one entry under the archive root (MILESTONES.md, section 3).
ModelState = Literal["complete", "in_progress", "incomplete"]

logger = logging.getLogger(__name__)


class ModelSummary(BaseModel):
    """One entry of the library, as the Library screen needs it."""

    dir_name: str
    state: ModelState
    # The fields below carry meaning only when the state is complete; they stay
    # None otherwise so the UI can tell "not archived yet" from "archived,
    # size zero".
    repo_id: str | None = None
    requested_revision: str | None = None
    revision: str | None = None
    archived_at: str | None = None
    updated_at: str | None = None
    total_size: int | None = None
    partial: bool | None = None


class ScanResult(BaseModel):
    """The whole library in one scan, plus what the scan refused to touch."""

    models: list[ModelSummary]
    #: Names of symlinked entries under the root: skipped, never followed.
    skipped: list[str]


def scan_library(models_root: Path, config_dir: Path) -> ScanResult:
    """List the archive under *models_root*, one summary per model directory.

    Job state is looked up by directory name, because before the manifest
    exists the directory name is all an entry has. A missing or unreadable
    archive root is an empty library, not an error: the app still starts and
    can say why it cannot archive anything.
    """
    try:
        entries = sorted(models_root.iterdir(), key=lambda entry: entry.name)
    except OSError:
        return ScanResult(models=[], skipped=[])

    models: list[ModelSummary] = []
    skipped: list[str] = []
    for entry in entries:
        name = entry.name
        if name.startswith("."):
            continue  # rule 9: dot-directories are invisible to every scan
        if entry.is_symlink():
            # Rule 1: never follow, never list as a model. Reported so the
            # owner can remove the link.
            logger.warning("library scan skipped %s: it is a symlink", name)
            skipped.append(name)
            continue
        if not entry.is_dir():
            continue
        models.append(summarise_model(name, entry, config_dir))
    return ScanResult(models=models, skipped=skipped)


def summarise_manifest(name: str, manifest: Manifest) -> ModelSummary:
    """The summary of one readable manifest, wherever it was read from."""
    return ModelSummary(
        dir_name=name,
        state="complete",
        repo_id=manifest.repo_id,
        requested_revision=manifest.requested_revision,
        revision=manifest.revision,
        archived_at=manifest.archived_at,
        updated_at=manifest.updated_at,
        total_size=manifest.total_size,
        partial=len(manifest.files) < len(manifest.upstream_files),
    )


def summarise_model(name: str, model_dir: Path, config_dir: Path) -> ModelSummary:
    """The summary of one model directory, by manifest first, job state second."""
    manifest = read_manifest(model_dir)
    if manifest is not None:
        return summarise_manifest(name, manifest)
    state = read_job_state(_state_file(config_dir, name))
    if state is not None and state.status == "in_progress":
        return ModelSummary(dir_name=name, state="in_progress")
    return ModelSummary(dir_name=name, state="incomplete")


def _state_file(config_dir: Path, dir_name: str) -> Path:
    """The job state file of the entry called *dir_name*, by name and not by id.

    ``jobs.state.state_path`` takes a repository id; before the manifest
    exists the id lives in the state file, so the scan reaches the file the
    same way the frozen module names it.
    """
    return jobs_dir(config_dir) / (dir_name + JOB_STATE_SUFFIX)
