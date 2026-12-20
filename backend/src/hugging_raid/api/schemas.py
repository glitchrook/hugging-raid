"""Pydantic models for API payloads. One model per payload, no bare dicts.

The library routes of M1 describe the archive (MILESTONES.md sections 3 to 5)
through these models. Domain models that are already Pydantic — the manifest's
file entries, the hub block — are reused as field types so the API can never
drift from the storage contract.
"""

from __future__ import annotations

import unicodedata
from typing import Any, Final, Literal

from pydantic import BaseModel, Field, model_validator

from hugging_raid.archive.edits import EditedField, UserEdits
from hugging_raid.archive.manifest import ArchivedFile, HubBlock, ToolBlock, UpstreamFile
from hugging_raid.archive.scanner import ModelSummary
from hugging_raid.archive.updates import UpdateRecord
from hugging_raid.hub.contract import HubCard, HubSafetensors
from hugging_raid.jobs.state import JobFile, JobStatusName

JobStatus = JobStatusName


class HealthResponse(BaseModel):
    """The body of ``GET /api/health``."""

    status: Literal["ok"]
    version: str


class ModelsResponse(BaseModel):
    """The body of ``GET /api/models``: the whole library, one scan."""

    models: list[ModelCard]
    #: Entries under the archive root that are symlinks: skipped, never followed.
    skipped: list[str]
    #: Bytes free on the archive root, the measure the worker's space check uses.
    free_space: int
    #: The archive root's size in bytes. With what the models take (each card's
    #: `total_size`), the UI draws what the archive holds of the disk.
    total_space: int


class ModelCard(ModelSummary):
    """One card of the Library screen: every field MILESTONES.md §4 names.

    ``format``, ``quantization`` and ``runtime`` are derived on every read and
    never stored (D7); an empty list means "unknown", so the same placeholder
    serves an incomplete model and a complete one without a signal. The hub
    fields are the ones captured at archive time; ``license``, ``tags`` and
    ``parameter_count`` are None/empty when the model is not complete or the
    archive predates the metadata.
    """

    format: list[str] = Field(default_factory=list)
    quantization: list[str] = Field(default_factory=list)
    runtime: list[str] = Field(default_factory=list)
    license: str | None = None
    tags: list[str] = Field(default_factory=list)
    parameter_count: int | None = None
    #: The §4 fields the owner has overridden (D26), in the canonical order.
    edited_fields: list[EditedField] = Field(default_factory=list)
    #: The owner's stored overrides, when there are any.
    edits: UserEdits | None = None
    #: The last upstream check's answer (D28), when there is one.
    update: UpdateRecord | None = None
    #: The status of the model's job when it waits for the download hours
    #: (``scheduled`` or ``suspended``, D31), so a row can say so and offer
    #: "Start now". A running job is known live; any other job is None here.
    job_status: JobStatus | None = None


class JobView(BaseModel):
    """One archive job, live or persisted, as the UI shows it.

    ``requested_revision``, ``revision``, ``is_update`` and ``selected_files``
    come from the persisted job state, so a retry can re-request exactly what
    the job was started with (M4-6). While a job runs without a state file they
    are unknown and read ``None``, ``None``, ``False`` and ``[]``.
    """

    repo_id: str
    dir_name: str
    status: JobStatus
    error: str | None = None
    running: bool = False
    files_done: int = 0
    files_total: int = 0
    #: Finished files' sizes plus the current file's bytes.
    bytes_done: int = 0
    #: The selected files' total size.
    bytes_total: int = 0
    current_file: str | None = None
    current_file_bytes: int = 0
    current_file_total: int = 0
    #: Every selected file, so the UI can show the whole file table; while the
    #: job runs, which ones are in flight and how much of each has arrived.
    files: list[JobFile] = Field(default_factory=list)
    #: The revision the owner asked for (a branch or tag name), from the state.
    requested_revision: str | None = None
    #: The resolved full commit SHA, from the state.
    revision: str | None = None
    #: True for a job that rewrites an already complete archive (M2 Update).
    is_update: bool = False
    #: True for a job started with "Start now" (D31).
    override_schedule: bool = False
    #: The selected files' paths, exactly what a retry sends back.
    selected_files: list[str] = Field(default_factory=list)


class JobDone(BaseModel):
    """The last frame of a job's event stream: how it ended."""

    repo_id: str
    dir_name: str
    outcome: Literal["complete", "failed", "paused", "scheduled", "suspended"]
    error: str | None = None


class ModelDetail(ModelCard):
    """One model in full, as the Detail screen needs it (section 4).

    The manifest fields are present exactly when the state is complete; the
    job is present when the model is not complete and a job state exists.
    """

    #: The directory another container gets, as an absolute path.
    path: str
    upstream_files: list[UpstreamFile] | None = None
    files: list[ArchivedFile] | None = None
    hub: HubBlock | None = None
    tool: ToolBlock | None = None
    job: JobView | None = None


# ------------------------------------------------------------------- edits

#: The longest one-line answer the owner may give (D26).
_TEXT_LIMIT: Final = 120
#: The longest one item of a list answer, after stripping.
_ITEM_LIMIT: Final = 64
#: The most items one list keeps, after empty and duplicate items are dropped.
_ITEM_COUNT_LIMIT: Final = 16
#: A parameter count the UI can still format; far above any real model.
_PARAMETER_COUNT_LIMIT: Final = 10**15


def _refuse_control_characters(text: str, field: str) -> None:
    """Refuse Unicode control characters, which never belong in a label."""
    if any(unicodedata.category(character) == "Cc" for character in text):
        raise ValueError(f"{field} must not contain control characters")


def _clean_text(value: str | None, field: str, limit: int) -> str | None:
    """Strip *value*; blank becomes None, and over-long text is refused."""
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    if len(text) > limit:
        raise ValueError(f"{field} must be at most {limit} characters")
    _refuse_control_characters(text, field)
    return text


def _clean_list(value: list[str] | None, field: str) -> list[str] | None:
    """Clean one list answer: strip, drop empty and duplicate items, then bound it."""
    if value is None:
        return None
    cleaned: list[str] = []
    for item in value:
        text = item.strip()
        if not text:
            continue  # an empty item is dropped, not an error
        if len(text) > _ITEM_LIMIT:
            raise ValueError(f"each {field} item must be at most {_ITEM_LIMIT} characters")
        _refuse_control_characters(text, field)
        if text not in cleaned:
            cleaned.append(text)
    if len(cleaned) > _ITEM_COUNT_LIMIT:
        raise ValueError(f"{field} must have at most {_ITEM_COUNT_LIMIT} items")
    return cleaned


class EditsPutRequest(BaseModel):
    """The body of ``PUT /api/models/{dir_name}/edits`` (D26).

    ``None`` means "not edited" and an explicit empty list means "show as
    unknown". Text is stripped, blank text becomes ``None``, and list fields
    lose empty and duplicate items, so only what the owner meant is stored.
    """

    format: list[str] | None = None
    quantization: list[str] | None = None
    runtime: list[str] | None = None
    license: str | None = None
    parameter_count: int | None = Field(default=None, ge=1, le=_PARAMETER_COUNT_LIMIT)
    tags: list[str] | None = None

    @model_validator(mode="after")
    def _clean_the_answers(self) -> EditsPutRequest:
        self.license = _clean_text(self.license, "license", _TEXT_LIMIT)
        self.format = _clean_list(self.format, "format")
        self.quantization = _clean_list(self.quantization, "quantization")
        self.runtime = _clean_list(self.runtime, "runtime")
        self.tags = _clean_list(self.tags, "tags")
        return self


class EditsResponse(BaseModel):
    """The body of the edits routes: what is stored, and which fields it sets."""

    edits: UserEdits
    edited_fields: list[EditedField]


class PrepareRequest(BaseModel):
    """The body of ``POST /api/models/prepare``: step 1, parse the input.

    ``revision`` is None when the owner did not name one, so a revision the
    URL itself carried can still win.
    """

    input: str
    revision: str | None = None


class PrepareFile(BaseModel):
    """One file the Hub lists for a repository, before anything is archived."""

    path: str
    size: int = Field(ge=0)
    #: The SHA-256 the Hub states for a file it stores with Git LFS. It is the
    #: Hub's word, not a hash this app computed, and ``None`` for a plain blob.
    #: It never reaches the manifest: there, a hash is always computed locally.
    sha256: str | None = None


class PrepareResponse(BaseModel):
    """Steps 2 and 3, plus the model page's descriptive Hub fields."""

    repo_id: str
    requested_revision: str
    revision: str
    files: list[PrepareFile]
    gated: bool
    already_archived: bool
    #: The Hub's descriptive answer, all from the same ``model_info`` call.
    author: str | None = None
    #: ISO 8601 with a ``Z``, the same rendering as the Hub search.
    created_at: str | None = None
    last_modified: str | None = None
    downloads: int | None = None
    likes: int | None = None
    trending_score: float | None = None
    pipeline_tag: str | None = None
    library_name: str | None = None
    tags: list[str] = Field(default_factory=list)
    card: HubCard | None = None
    safetensors: HubSafetensors | None = None
    #: The pinned revision of the complete archive, when there is one.
    archived_revision: str | None = None
    #: Bytes free on the archive root, the same measure as the library listing.
    free_space: int


class StartRequest(BaseModel):
    """The body of ``POST /api/models``: steps 1 to 4 (None selection means all files)."""

    repo_id: str
    revision: str | None = None
    selected_files: list[str] | None = None


class UpdateRequest(BaseModel):
    """The body of ``POST /api/models/{dir_name}/update`` (M2).

    ``revision`` defaults to ``main``; None ``selected_files`` means every file
    at that revision. The repository id itself is never taken from this body:
    it comes from the manifest of the directory being updated.
    """

    revision: str | None = None
    selected_files: list[str] | None = None


class StartResponse(BaseModel):
    """The body of a started job (HTTP 202)."""

    repo_id: str
    dir_name: str
    status: JobStatus


class CancelResponse(BaseModel):
    """The body of ``POST /api/jobs/{repo_id}/cancel``."""

    repo_id: str
    status: Literal["cancelling", "paused", "failed"]


# ------------------------------------------------------------------- updates


class CheckRequest(BaseModel):
    """The body of ``POST /api/updates/check`` (M5).

    ``None`` means every complete archive; a list names the models to check.
    """

    dir_names: list[str] | None = None


class CheckProgress(BaseModel):
    """The body of both check routes: what a poll needs, and nothing else.

    A check is not a job: it has no event stream and no entry in the dock.
    """

    running: bool
    done: int = Field(ge=0)
    total: int = Field(ge=0)
    failures: int = Field(ge=0)


class DeleteResponse(BaseModel):
    """The body of ``DELETE /api/models/{dir_name}``."""

    dir_name: str
    deleted: Literal["incomplete", "complete"]


class HubSearchModel(BaseModel):
    """One model the Hub found for a search, as the Add screen shows it."""

    repo_id: str
    pipeline_tag: str | None = None
    library_name: str | None = None
    downloads: int | None = None
    likes: int | None = None
    gated: Literal["auto", "manual"] | None = None
    last_modified: str | None = None
    created_at: str | None = None
    tags: list[str] = Field(default_factory=list)
    parameter_count: int | None = None


class SearchResponse(BaseModel):
    """The body of ``GET /api/hub/search``: models only."""

    models: list[HubSearchModel]
    has_more: bool = False


class DownloadHoursPutRequest(BaseModel):
    """The body of ``PUT /api/download-hours``: two times of day, ``HH:MM``."""

    start: str
    end: str


class DownloadHoursZone(BaseModel):
    """The zone the download hours are read in: the container's own ``TZ``."""

    #: Its name as ``TZ`` spells it, or the system's (``UTC`` in the image).
    name: str
    #: False when ``TZ`` names a zone the container does not know: the hours
    #: are then read in the system's zone, which is not what was asked for.
    known: bool
    #: The container's clock now, as ISO 8601 with its offset.
    now: str
    #: The offset from UTC in minutes at *now*.
    utc_offset_minutes: int


class DownloadHoursResponse(BaseModel):
    """The download hours (D30), and whether the window is open right now."""

    start: str
    end: str
    #: False when the two times are equal: no schedule, every hour is allowed.
    enabled: bool
    open: bool
    zone: DownloadHoursZone
    #: When whether the window is open next flips, ISO 8601; None without a schedule.
    next_change: str | None = None


class VerifyResponse(BaseModel):
    """The body of ``POST /api/models/{dir_name}/verify``.

    ``report`` is the verify module's own result; its shape belongs to
    ``archive/verify.py``, which arrives with the rest of M1.
    """

    dir_name: str
    report: dict[str, Any] = Field(default_factory=dict)
