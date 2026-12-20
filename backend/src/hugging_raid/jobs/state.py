"""Job state: what survives a restart, under `<config>/jobs/`.

One JSON file per job, named after the model directory. It holds the expected
list saved at step 3 of MILESTONES.md section 5, the chosen files with their
progress, and the hash cache keyed by path, size and modification time, so a
restart neither downloads nor hashes a finished file again.

The file is written the same way the manifest is: temporary file, then rename.
A job state that cannot be read or validated is treated as absent, which makes
the model `incomplete` rather than `in_progress` (MILESTONES.md §3).
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, Field, field_validator

from hugging_raid.archive.manifest import HubBlock, UpstreamFile, now_utc_iso
from hugging_raid.archive.paths import model_dir_name

STATE_VERSION: Final = 1
JOB_STATE_SUFFIX = ".json"

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")

#: The status of one selected file.
FileStatus = Literal["pending", "downloaded", "done"]

#: Every status a job can have (MILESTONES.md section 3, "State of a job").
JobStatusName = Literal["in_progress", "failed", "paused", "scheduled", "suspended"]
#: The statuses that wait for the download hours to open and then begin by
#: themselves (D31). A ``paused`` job never does.
WAITING_STATUSES: Final = ("scheduled", "suspended")


def jobs_dir(config_dir: Path) -> Path:
    """Where job state lives under *config_dir*."""
    return config_dir / "jobs"


class SelectedFile(BaseModel):
    """One file the owner chose to archive, and where its download stands."""

    path: str
    expected_size: int = Field(ge=0)
    status: FileStatus = "pending"

    @field_validator("path")
    @classmethod
    def _path_is_relative(cls, value: str) -> str:
        if value.startswith("/") or ".." in value.split("/") or "\\" in value:
            raise ValueError(f"{value!r} is not a safe relative file path")
        return value


class JobFile(SelectedFile):
    """One selected file as a running job shows it. Live only, never persisted.

    ``status`` is the persisted word (pending, downloaded, done) and changes
    only when a whole file has arrived. While several files download at once
    (D5), ``in_flight`` and ``received`` say which ones are arriving now and
    how much of each is there (owner, 2026-12-09: the list could not tell a
    waiting file from one that was being downloaded).
    """

    in_flight: bool = False
    received: int = Field(default=0, ge=0)


class HashCacheEntry(BaseModel):
    """A locally computed hash, with the facts that make it still valid.

    The key is the file path; the size and the modification time in nanoseconds
    say whether the hash still describes the bytes on disk (MILESTONES.md
    section 5, step 7).
    """

    size: int = Field(ge=0)
    mtime_ns: int
    sha256: str

    @field_validator("sha256")
    @classmethod
    def _sha256_is_hex(cls, value: str) -> str:
        if not _SHA256_PATTERN.fullmatch(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value


class JobState(BaseModel):
    """The whole state of one archive job."""

    schema_version: Literal[1] = STATE_VERSION
    repo_id: str
    requested_revision: str
    revision: str
    upstream_files: list[UpstreamFile]
    selected_files: list[SelectedFile]
    hub: HubBlock
    #: ``paused`` is a job the owner stopped, kept so it can be resumed. A
    #: state file written before the rename says ``cancelled`` for the same
    #: thing and is read as ``paused``. ``scheduled`` and ``suspended`` wait
    #: for the download hours to open and begin by themselves (D31).
    status: JobStatusName = "in_progress"
    error: str | None = None
    #: True for a job started with "Start now": it runs outside the download
    #: hours until it ends (D31). Old state files read as False.
    override_schedule: bool = False
    #: True while this job rewrites the manifest of an already complete archive
    #: (M2 Update). Old state files without the field read as False.
    is_update: bool = False
    hashes: dict[str, HashCacheEntry] = Field(default_factory=dict)
    created_at: str
    updated_at: str

    @field_validator("status", mode="before")
    @classmethod
    def _cancelled_reads_as_paused(cls, value: object) -> object:
        if value == "cancelled":
            return "paused"
        return value

    @field_validator("revision")
    @classmethod
    def _revision_is_a_commit(cls, value: str) -> str:
        if not re.fullmatch(r"[0-9a-f]{40}", value):
            raise ValueError("revision must be a full commit sha, 40 hex characters")
        return value


def state_path(config_dir: Path, repo_id: str) -> Path:
    """The job state file for *repo_id*."""
    return jobs_dir(config_dir) / (model_dir_name(repo_id) + JOB_STATE_SUFFIX)


def new_job_state(
    *,
    repo_id: str,
    requested_revision: str,
    revision: str,
    upstream: list[UpstreamFile],
    hub: HubBlock,
    selected: list[str] | None = None,
    is_update: bool = False,
) -> JobState:
    """A fresh job for everything step 3 of section 5 resolved.

    `selected` is the owner's file choice as repository paths; None means all of
    them. The hub metadata is captured here so the manifest is written at the
    end without another network call.

    `is_update` marks a job that rewrites the manifest of an archive that was
    already complete: its restart path differs (the old manifest is expected to
    be there), and a failure must warn that the archive may no longer match it.
    """
    chosen = set() if selected is None else set(selected)
    if chosen - {file.path for file in upstream}:
        raise ValueError("the selection names files that are not in the repository")
    selected_files = [
        SelectedFile(path=file.path, expected_size=file.size)
        for file in upstream
        if selected is None or file.path in chosen
    ]
    now = now_utc_iso()
    return JobState(
        repo_id=repo_id,
        requested_revision=requested_revision,
        revision=revision,
        upstream_files=[file.model_copy() for file in upstream],
        selected_files=selected_files,
        hub=hub,
        is_update=is_update,
        created_at=now,
        updated_at=now,
    )


def read_job_state(path: Path) -> JobState | None:
    """The job state at *path*, or None when there is none we can trust."""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    try:
        return JobState.model_validate(data)
    except Exception:
        return None


def write_job_state(config_dir: Path, state: JobState) -> Path:
    """Persist *state* atomically under the jobs directory; return its path."""
    directory = jobs_dir(config_dir)
    directory.mkdir(parents=True, exist_ok=True)
    destination = state_path(config_dir, state.repo_id)
    temporary = directory / (destination.name + f".tmp-{os.getpid()}")
    payload = json.dumps(state.model_dump(mode="json"), indent=2)
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(payload)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, destination)
    return destination


def remove_job_state(config_dir: Path, repo_id: str) -> None:
    """Delete the job state of *repo_id*, if any. Used when a model completes or is deleted."""
    state_path(config_dir, repo_id).unlink(missing_ok=True)
