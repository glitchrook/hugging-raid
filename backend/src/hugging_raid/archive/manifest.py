"""`hugging-raid.manifest.json`, version 1: the source of truth and the completion marker.

The schema is MILESTONES.md, section 3, "Manifest, version 1". Two rules shape this
module (AGENTS.md, rule 2):

* the manifest is written last, as a temporary file followed by a rename;
* a manifest that cannot be read and validated is treated as absent, whatever
  the reason — truncated, not JSON, or not the schema we know.
"""

from __future__ import annotations

import json
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

MANIFEST_NAME = "hugging-raid.manifest.json"
MANIFEST_VERSION: Final = 1

_SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
_REVISION_PATTERN = re.compile(r"^[0-9a-f]{40}$")


def now_utc_iso() -> str:
    """A UTC timestamp as ISO 8601, for `archived_at` and job state."""
    return datetime.now(UTC).isoformat()


class UpstreamFile(BaseModel):
    """One file as the Hub reported it at the pinned revision."""

    path: str
    size: int = Field(ge=0)


class ArchivedFile(BaseModel):
    """One archived file, with the hash this app computed locally (D4)."""

    path: str
    size: int = Field(ge=0)
    sha256: str

    @field_validator("sha256")
    @classmethod
    def _sha256_is_hex(cls, value: str) -> str:
        if not _SHA256_PATTERN.fullmatch(value):
            raise ValueError("sha256 must be 64 lowercase hex characters")
        return value


class HubBlock(BaseModel):
    """What the Hub said about the model at archive time, captured once (MILESTONES.md §3)."""

    license: str | None = None
    pipeline_tag: str | None = None
    library_name: str | None = None
    tags: list[str] = Field(default_factory=list)
    gated: bool = False
    card: dict[str, Any] = Field(default_factory=dict)


class ToolBlock(BaseModel):
    """Which tools wrote this manifest."""

    version: str
    huggingface_hub: str


class Manifest(BaseModel):
    """The complete manifest, version 1."""

    manifest_version: Literal[1] = MANIFEST_VERSION
    repo_id: str
    requested_revision: str
    revision: str
    archived_at: str
    updated_at: str | None = None
    state: Literal["complete"] = "complete"
    upstream_files: list[UpstreamFile]
    files: list[ArchivedFile]
    total_size: int = Field(ge=0)
    hub: HubBlock
    tool: ToolBlock

    @field_validator("revision")
    @classmethod
    def _revision_is_a_commit(cls, value: str) -> str:
        if not _REVISION_PATTERN.fullmatch(value):
            raise ValueError("revision must be a full commit sha, 40 hex characters")
        return value

    @field_validator("archived_at")
    @classmethod
    def _archived_at_is_a_timestamp(cls, value: str) -> str:
        try:
            datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError("archived_at must be ISO 8601") from exc
        return value

    @field_validator("updated_at")
    @classmethod
    def _updated_at_is_a_timestamp(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                datetime.fromisoformat(value)
            except ValueError as exc:
                raise ValueError("updated_at must be ISO 8601") from exc
        return value

    @model_validator(mode="after")
    def _total_is_the_sum(self) -> Manifest:
        expected = sum(file.size for file in self.files)
        if self.total_size != expected:
            raise ValueError(f"total_size is {self.total_size}, but the files sum to {expected}")
        return self


def manifest_path(model_dir: Path) -> Path:
    """Where the manifest lives in *model_dir*."""
    return model_dir / MANIFEST_NAME


def read_manifest(model_dir: Path) -> Manifest | None:
    """The manifest of *model_dir*, or None when there is none we can trust.

    A missing file, a truncated write, anything that is not JSON, and anything
    that does not satisfy the schema: all are "no manifest" (AGENTS.md, rule 2).
    So is a manifest that is itself a symlink (rule 1): the directory has no
    manifest *of its own*, and following the link would borrow another
    directory's repository id, revision and sizes through it.
    """
    path = manifest_path(model_dir)
    if path.is_symlink():
        # A link is not this directory's file; never read through it (rule 1).
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    try:
        return Manifest.model_validate(data)
    except Exception:
        return None


def write_manifest(model_dir: Path, manifest: Manifest) -> None:
    """Write *manifest* into *model_dir*, atomically: temporary file, then rename.

    The bytes reach the disk before the rename, so a crash halfway leaves either
    the old state or the new one, never a half-written manifest.
    """
    destination = manifest_path(model_dir)
    payload = json.dumps(manifest.model_dump(mode="json"), indent=2, sort_keys=False)
    temporary = model_dir / f"{MANIFEST_NAME}.tmp-{os.getpid()}"
    with temporary.open("w", encoding="utf-8") as stream:
        stream.write(payload)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, destination)
    _fsync_directory(model_dir)


def _fsync_directory(directory: Path) -> None:
    """Persist the rename itself. Not every file system allows this; failure is ignored."""
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)
