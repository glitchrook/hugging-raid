"""The API routes: liveness, and the library, job and search routes.

JSON under ``/api/`` only, every failure in the one error envelope
(``errors.py``), no CORS. Library routes reach the archive through two
objects on ``app.state``: the settings and the ``JobManager`` (both put there
by ``create_app``). The job manager is the seam the tests swap: it carries a
``HubClient`` (usually a fake) and the injectable sleeper and disk probe. The

M2 adds the card and Detail fields of MILESTONES.md section 4 (derived on
every read, D7), free space, server-sent job events, Hub search, Update and
Delete of a finished archive.

The editable-details half (D26) adds ``PUT`` and ``DELETE`` of one model's
edits: one JSON file under ``/config/edits``, never a write under ``/models``.

M5's upstream awareness adds the check routes: ``POST /api/updates/check``
 queues one in-process check (all models, or the named ones) whose progress
 is polled with ``GET /api/updates/check``; every answer lands in one JSON
 file under ``/config/updates``, and the card and Detail carry the last one.

Step 1 of MILESTONES.md section 5 — parsing what the owner pasted — lives in
``parse_input`` at the bottom of this module, one function so tests can stub
it: it defers to ``hub.parse`` when that module has landed, and until then
covers the three M1 forms itself.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Annotated, Final, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

import hugging_raid
from hugging_raid.api.schemas import (
    CancelResponse,
    CheckProgress,
    CheckRequest,
    DeleteResponse,
    DownloadHoursPutRequest,
    DownloadHoursResponse,
    EditsPutRequest,
    EditsResponse,
    HealthResponse,
    HubSearchModel,
    JobDone,
    JobStatus,
    JobView,
    ModelCard,
    ModelDetail,
    ModelsResponse,
    PrepareFile,
    PrepareRequest,
    PrepareResponse,
    SearchResponse,
    StartRequest,
    StartResponse,
    UpdateRequest,
    VerifyResponse,
)
from hugging_raid.archive.detail_cache import (
    has_detail_caches,
    list_detail_caches,
    read_detail_cache,
    refresh_all_copies,
    remove_detail_cache,
    write_detail_cache,
)
from hugging_raid.archive.download_hours import (
    DownloadHours,
    write_download_hours,
)
from hugging_raid.archive.edits import UserEdits, delete_edits, read_edits, write_edits
from hugging_raid.archive.manifest import (
    HubBlock,
    Manifest,
    read_manifest,
)
from hugging_raid.archive.paths import (
    InvalidModelDirName,
    InvalidRepoId,
    model_dir_name,
    validate_model_dir_name,
    validate_repo_id,
)
from hugging_raid.archive.scanner import (
    ModelSummary,
    ScanResult,
    summarise_manifest,
    summarise_model,
)
from hugging_raid.archive.updates import delete_update, read_update
from hugging_raid.classify import classify
from hugging_raid.classify.classifier import UNKNOWN, Classification
from hugging_raid.classify.reader import repository_file_reader
from hugging_raid.errors import ErrorEnvelope
from hugging_raid.hub.contract import (
    AccessDenied,
    HubError,
    RepoNotFound,
)
from hugging_raid.jobs.state import JOB_STATE_SUFFIX, WAITING_STATUSES, jobs_dir, read_job_state
from hugging_raid.jobs.worker import (
    MAX_SEARCH_OFFSET,
    AlreadyArchived,
    CheckAlreadyRunning,
    ClientUnavailable,
    DirectoryCollision,
    FreeSpaceUnavailable,
    InvalidSelection,
    JobAlreadyRunning,
    JobError,
    JobManager,
    JobNotFound,
    ManifestNameConflict,
    NotACompleteArchive,
    NotEnoughSpace,
)
from hugging_raid.settings import Settings

router = APIRouter(prefix="/api")

logger = logging.getLogger(__name__)


@router.get(
    "/health",
    response_model=HealthResponse,
    responses={500: {"model": ErrorEnvelope, "description": "One error shape for every failure."}},
)
async def read_health() -> HealthResponse:
    """Liveness, with the application version so the UI can show it."""
    return HealthResponse(status="ok", version=hugging_raid.__version__)


def get_settings(request: Request) -> Settings:
    """The settings this app runs with (on ``app.state`` by ``create_app``)."""
    configured = getattr(request.app.state, "settings", None)
    if not isinstance(configured, Settings):  # pragma: no cover - create_app always wires it
        raise HTTPException(status_code=500, detail="the settings are not wired")
    return configured


def get_manager(request: Request) -> JobManager:
    """The job manager of this app (on ``app.state`` by ``create_app``)."""
    manager = getattr(request.app.state, "jobs", None)
    if not isinstance(manager, JobManager):  # pragma: no cover - create_app always wires it
        raise HTTPException(status_code=500, detail="the job manager is not wired")
    return manager


Manager = Annotated[JobManager, Depends(get_manager)]
AppSettings = Annotated[Settings, Depends(get_settings)]


@router.get("/models", response_model=ModelsResponse)
async def list_models(manager: Manager, settings: AppSettings, scan: bool = True) -> ModelsResponse:
    """The library, from the scan's copies under ``/config`` (D29).

    ``scan=true``, the default, reads the archive root first and makes the
    copies say exactly what is there; the UI asks for that only when the
    owner does. Otherwise the copies answer, and they are read again if there
    are none at all (the first start after the upgrade). Every card carries
    the derived fields of section 4 and the listing says how much room is
    left on the archive.
    """
    # Either way the work is off the event loop: a real scan can wait on a
    # disk that spins down, and that must stall no job and no stream.
    if scan or not has_detail_caches(settings.config_dir):
        result, cards = await asyncio.to_thread(
            _scan_cards, settings.models_root, settings.config_dir
        )
    else:
        result, cards = await asyncio.to_thread(_copied_cards, settings.config_dir)
    try:
        free_space, total_space = manager.storage_space()
    except JobError as exc:
        raise _translate(exc) from exc
    return ModelsResponse(
        models=cards, skipped=result.skipped, free_space=free_space, total_space=total_space
    )


def _scan_cards(models_root: Path, config_dir: Path) -> tuple[ScanResult, list[ModelCard]]:
    """Read the archive root for real, keep what it says, and answer from that."""
    result = refresh_all_copies(models_root, config_dir)
    return result, _copied_cards(config_dir)[1]


def _copied_cards(config_dir: Path) -> tuple[ScanResult, list[ModelCard]]:
    """The library as the copies tell it, touching nothing under the archive root.

    A running job is known from its state file under ``/config``, as it always
    was; an unfinished model whose job has stopped is ``incomplete``.
    """
    models: list[ModelSummary] = []
    cards: list[ModelCard] = []
    for cache in list_detail_caches(config_dir):
        manifest = cache.manifest
        if cache.state == "complete" and manifest is not None:
            summary = summarise_manifest(cache.dir_name, manifest)
        else:
            summary = ModelSummary(dir_name=cache.dir_name, state="incomplete")
        state = read_job_state(_state_file_by_name(config_dir, cache.dir_name))
        if summary.state != "complete" and state is not None and state.status == "in_progress":
            summary.state = "in_progress"
        card = ModelCard(**summary.model_dump())
        if state is not None and state.status in WAITING_STATUSES:
            card.job_status = state.status
        # The last check's answer rides along whatever the model's state is; a
        # missing or unreadable record is None and never breaks the listing.
        card.update = read_update(config_dir, cache.dir_name)
        if manifest is not None and summary.state == "complete":
            _fill_derived(card, manifest, cache.classification())
            _apply_edits(card, config_dir, cache.dir_name)
        models.append(summary)
        cards.append(card)
    return ScanResult(models=models, skipped=[]), cards


# ------------------------------------------------------------------- updates


@router.post(
    "/updates/check",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=CheckProgress,
    responses={404: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def check_updates(body: CheckRequest, manager: Manager) -> CheckProgress:
    """Queue one upstream check of every complete archive, or of the named ones.

    The check is not a job: it runs as one task inside the manager, never in
    the job registry, and its progress is polled. Nothing under the models
    root is touched (D28); the answers land under ``/config/updates``.
    """
    try:
        await manager.check_updates(body.dir_names)
    except (JobError, InvalidModelDirName) as exc:
        raise _translate(exc) from exc
    return CheckProgress(**asdict(manager.check_progress()))


@router.get(
    "/updates/check",
    response_model=CheckProgress,
)
async def check_updates_progress(manager: Manager) -> CheckProgress:
    """The check's own progress, for polling: no stream, no job entry."""
    return CheckProgress(**asdict(manager.check_progress()))


@router.get(
    "/models/{dir_name}",
    response_model=ModelDetail,
    responses={404: {"model": ErrorEnvelope}},
)
async def model_detail(dir_name: str, manager: Manager, settings: AppSettings) -> ModelDetail:
    """One model in full: the manifest when complete, the job when not."""
    safe = _require_dir_name(dir_name)
    # Reading the archive root can wake a disk that spins down: off the event loop.
    return await asyncio.to_thread(_model_detail, safe, manager, settings)


def _model_detail(safe: str, manager: Manager, settings: AppSettings) -> ModelDetail:
    model_dir = settings.models_root / safe
    # The last scan's copy answers at once, without touching the archive root
    # (D29). It exists only for a model the scan, or the job that finished it,
    # saw with a readable manifest.
    cached = read_detail_cache(settings.config_dir, safe)
    copied = cached.manifest if cached is not None and cached.state == "complete" else None
    if cached is not None and copied is not None:
        detail = ModelDetail(path=str(model_dir), **summarise_manifest(safe, copied).model_dump())
        detail.upstream_files = copied.upstream_files
        detail.files = copied.files
        detail.hub = copied.hub
        detail.tool = copied.tool
        _fill_derived(detail, copied, cached.classification())
        detail.update = read_update(settings.config_dir, safe)
        _apply_edits(detail, settings.config_dir, safe)
        _attach_waiting_job(detail, settings.config_dir, safe, manager)
        return detail
    if not model_dir.is_dir() or model_dir.is_symlink():
        raise HTTPException(status_code=404, detail=f"no model directory named {safe!r}")
    summary = summarise_model(safe, model_dir, settings.config_dir)
    detail = ModelDetail(path=str(model_dir), **summary.model_dump())
    # The last check's answer rides along whatever the model's state is; a
    # missing or unreadable record never breaks the Detail.
    detail.update = read_update(settings.config_dir, safe)
    manifest = read_manifest(model_dir)
    if manifest is not None:
        detail.upstream_files = manifest.upstream_files
        detail.files = manifest.files
        detail.hub = manifest.hub
        detail.tool = manifest.tool
        classification = classify(manifest, repository_file_reader(model_dir))
        _fill_derived(detail, manifest, classification)
        _apply_edits(detail, settings.config_dir, safe)
        # The slow read has been made once: keep it, for the next open.
        write_detail_cache(settings.config_dir, safe, manifest, classification)
        _attach_waiting_job(detail, settings.config_dir, safe, manager)
        return detail
    state = read_job_state(jobs_dir(settings.config_dir) / (safe + JOB_STATE_SUFFIX))
    if state is not None:
        if state.status in WAITING_STATUSES:
            detail.job_status = state.status
        view = manager.job_view(state.repo_id)
        if view is not None:
            detail.job = JobView(**asdict(view))
    return detail


@router.post(
    "/models/prepare",
    response_model=PrepareResponse,
    responses={403: {"model": ErrorEnvelope}, 404: {"model": ErrorEnvelope}},
)
async def prepare_model(body: PrepareRequest, manager: Manager) -> PrepareResponse:
    """Steps 1 to 3: parse, resolve the sha, list the files, refuse the impossible."""
    try:
        parsed = parse_input(body.input)
        revision = body.revision if body.revision is not None else parsed.revision
        result = await manager.prepare(parsed.repo_id, revision)
    except (JobError, HubError, InvalidRepoId) as exc:
        raise _translate(exc) from exc
    try:
        free_space = manager.free_space()
    except JobError as exc:
        raise _translate(exc) from exc
    description = result.description
    details = description.details
    return PrepareResponse(
        repo_id=description.repo_id,
        requested_revision=description.requested_revision,
        revision=description.sha,
        files=[
            PrepareFile(path=file.path, size=file.size, sha256=file.sha256)
            for file in description.files
        ],
        gated=description.hub.gated,
        author=details.author,
        created_at=details.created_at,
        last_modified=details.last_modified,
        downloads=details.downloads,
        likes=details.likes,
        trending_score=details.trending_score,
        pipeline_tag=details.pipeline_tag,
        library_name=details.library_name,
        tags=details.tags,
        card=details.card,
        safetensors=details.safetensors,
        already_archived=result.already_archived,
        archived_revision=result.archived_revision,
        free_space=free_space,
    )


@router.post(
    "/models",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=StartResponse,
    responses={409: {"model": ErrorEnvelope}, 422: {"model": ErrorEnvelope}},
)
async def start_model(body: StartRequest, manager: Manager) -> StartResponse:
    """Steps 2 to 6: start the job, or refuse with 409 when archived or running."""
    revision = body.revision if body.revision is not None else "main"
    try:
        state = await manager.start(body.repo_id, revision, body.selected_files)
    except (JobError, HubError, InvalidRepoId) as exc:
        raise _translate(exc) from exc
    return StartResponse(
        repo_id=state.repo_id, dir_name=model_dir_name(state.repo_id), status=state.status
    )


# --------------------------------------------------------------------- events

#: How often the event stream asks the job manager for the current view.
_POLL_INTERVAL_SECONDS: Final = 0.25
#: The smallest gap between two ordinary job frames: about 4 per second at most.
_JOB_EVENT_INTERVAL_SECONDS: Final = 0.25
#: A comment frame is sent at least this often while nothing changes.
_KEEP_ALIVE_SECONDS: Final = 15.0


@router.get(
    # Registered before the catch-all job route: `/jobs/{repo_id:path}` would
    # otherwise swallow the `/events` suffix as part of the repository id.
    "/jobs/{repo_id:path}/events",
    responses={
        200: {
            "model": JobDone,
            "content": {"text/event-stream": {}},
            "description": (
                "text/event-stream: `event: job` frames whose data is the JobView "
                "JSON, a final `event: done` frame whose data is JobDone, and "
                "`: keep-alive` comments while nothing changes."
            ),
        },
        404: {"model": ErrorEnvelope},
    },
)
async def job_events(
    repo_id: str, request: Request, manager: Manager, settings: AppSettings
) -> StreamingResponse:
    """One job as server-sent events, from connect until it is over.

    The frames are polled from ``JobManager.job_view`` — no new plumbing (D11).
    A stream opened on a finished archive that has no job gets ``done`` and
    closes at once.
    """
    try:
        validate_repo_id(repo_id)
        view = manager.job_view(repo_id)
    except InvalidRepoId as exc:
        raise HTTPException(status_code=404, detail=f"no job exists for {repo_id!r}") from exc
    dir_name = model_dir_name(repo_id)
    model_dir = settings.models_root / dir_name
    if view is None:
        manifest = read_manifest(model_dir)
        if manifest is None or manifest.repo_id != repo_id:
            raise HTTPException(
                status_code=404,
                detail=f"no live job, job state or model directory exists for {repo_id!r}",
            )
    headers = {"Cache-Control": "no-cache"}
    if request.scope.get("hugging_raid_original_method") == "HEAD":
        # HEAD is GET without the body: give it the stream's headers and a
        # closed, empty body, and never start a generator that would only end
        # when the job does.
        return StreamingResponse(iter(()), media_type="text/event-stream", headers=headers)
    return StreamingResponse(
        _job_event_frames(repo_id, dir_name, model_dir, manager),
        media_type="text/event-stream",
        headers=headers,
    )


async def _job_event_frames(
    repo_id: str, dir_name: str, model_dir: Path, manager: JobManager
) -> AsyncIterator[str]:
    """The frames of one job: ``job`` while it changes, one ``done``, then close.

    Ordinary changes are coalesced to at most about four frames a second; a
    status change is sent at once. When the job state disappears without a
    manifest — the owner deleted the entry mid-stream — the stream closes
    without a ``done`` frame: there is nothing left to report an outcome for.
    """
    last_payload: str | None = None
    last_status: JobStatus | None = None
    last_job_event = 0.0
    last_frame = time.monotonic()
    while True:
        view = manager.job_view(repo_id)
        if view is None:
            manifest = read_manifest(model_dir)
            if manifest is not None and manifest.repo_id == repo_id:
                yield _done_frame(JobDone(repo_id=repo_id, dir_name=dir_name, outcome="complete"))
            return
        text = JobView(**asdict(view)).model_dump_json()
        now = time.monotonic()
        if text != last_payload and (
            last_payload is None
            or view.status != last_status
            or now - last_job_event >= _JOB_EVENT_INTERVAL_SECONDS
        ):
            yield f"event: job\ndata: {text}\n\n"
            last_payload = text
            last_status = view.status
            last_job_event = now
            last_frame = now
        if not view.running:
            if view.status == "failed":
                yield _done_frame(
                    JobDone(repo_id=repo_id, dir_name=dir_name, outcome="failed", error=view.error)
                )
                return
            if view.status == "paused":
                yield _done_frame(
                    JobDone(repo_id=repo_id, dir_name=dir_name, outcome="paused", error=view.error)
                )
                return
            if view.status in ("scheduled", "suspended"):
                # It waits for the download hours (D31): the stream has nothing
                # more to say until it begins, which is a new stream.
                yield _done_frame(
                    JobDone(
                        repo_id=repo_id,
                        dir_name=dir_name,
                        outcome=view.status,
                        error=view.error,
                    )
                )
                return
        now = time.monotonic()
        if now - last_frame >= _KEEP_ALIVE_SECONDS:
            yield ": keep-alive\n\n"
            last_frame = now
        # Never sleep past the keep-alive deadline: the comment must arrive
        # within the promised 15 seconds even between two ordinary polls.
        until_keep_alive = last_frame + _KEEP_ALIVE_SECONDS - time.monotonic()
        await asyncio.sleep(max(0.0, min(_POLL_INTERVAL_SECONDS, until_keep_alive)))


def _done_frame(done: JobDone) -> str:
    """The one frame that ends a stream, exactly as it goes on the wire."""
    return f"event: done\ndata: {done.model_dump_json()}\n\n"


@router.get(
    "/jobs/{repo_id:path}",
    response_model=JobView,
    responses={404: {"model": ErrorEnvelope}},
)
async def job_status(repo_id: str, manager: Manager) -> JobView:
    """One job: live progress while it runs, the persisted state afterwards."""
    try:
        view = manager.job_view(repo_id)
    except InvalidRepoId as exc:
        raise HTTPException(status_code=404, detail=f"no job exists for {repo_id!r}") from exc
    if view is None:
        raise HTTPException(status_code=404, detail=f"no job exists for {repo_id!r}")
    return JobView(**asdict(view))


@router.get(
    "/hub/search",
    response_model=SearchResponse,
    responses={403: {"model": ErrorEnvelope}, 502: {"model": ErrorEnvelope}},
)
async def search_models(
    manager: Manager,
    q: Annotated[str, Query(description="The text to search model ids and names for.")],
    limit: Annotated[int, Query(ge=1, le=50)] = 50,
    offset: Annotated[int, Query(ge=0, le=MAX_SEARCH_OFFSET)] = 0,
) -> SearchResponse:
    """Search the Hub for models: the Add screen's search box (M2)."""
    if not q.strip():
        raise HTTPException(status_code=422, detail="q must not be empty or blank")
    try:
        page = await manager.search(q, limit, offset)
    except (HubError, InvalidRepoId) as exc:
        raise _translate(exc) from exc
    return SearchResponse(
        models=[
            HubSearchModel(
                repo_id=result.repo_id,
                pipeline_tag=result.pipeline_tag,
                library_name=result.library_name,
                downloads=result.downloads,
                likes=result.likes,
                gated=result.gated,
                last_modified=result.last_modified,
                created_at=result.created_at,
                tags=list(result.tags),
                parameter_count=result.parameter_count,
            )
            for result in page.models
        ],
        has_more=page.has_more,
    )


@router.post(
    "/jobs/{repo_id:path}/cancel",
    response_model=CancelResponse,
    responses={404: {"model": ErrorEnvelope}},
)
async def cancel_job(repo_id: str, manager: Manager) -> CancelResponse:
    """Cancel the job: a running one stops at its next progress tick."""
    try:
        outcome = await manager.cancel(repo_id)
    except (JobError, InvalidRepoId) as exc:
        raise _translate(exc) from exc
    return CancelResponse(repo_id=repo_id, status=outcome)


@router.get("/download-hours", response_model=DownloadHoursResponse)
async def read_hours_route(manager: Manager, settings: AppSettings) -> DownloadHoursResponse:
    """The download hours (D30), the zone they are read in, and whether the window is open."""
    return DownloadHoursResponse.model_validate(manager.download_hours_view())


@router.put(
    "/download-hours",
    response_model=DownloadHoursResponse,
    responses={422: {"model": ErrorEnvelope}},
)
async def put_download_hours(
    body: DownloadHoursPutRequest, manager: Manager, settings: AppSettings
) -> DownloadHoursResponse:
    """Save the download hours (D30). Two equal times mean no schedule.

    The jobs are brought in line with the new hours at once: a window that
    just closed suspends what runs, one that just opened starts what waits.
    """
    try:
        hours = DownloadHours.of(body.start, body.end)
    except ValueError as exc:
        # Not the validator's sentence: it quotes the value, and a 422 never
        # echoes the request body.
        raise HTTPException(
            status_code=422, detail="start and end must be times of day written HH:MM"
        ) from exc
    try:
        write_download_hours(settings.config_dir, hours)
    except OSError as exc:
        raise HTTPException(status_code=500, detail="Internal server error.") from exc
    logger.info(
        "download hours saved: from=%s, to=%s (%s)",
        hours.start_text,
        hours.end_text,
        "enabled" if hours.enabled else "disabled",
    )
    began = await manager.apply_schedule()
    if began:
        logger.info("download hours: %d waiting job(s) began", began)
    return DownloadHoursResponse.model_validate(manager.download_hours_view())


@router.post(
    "/models/{dir_name}/start-now",
    response_model=StartResponse,
    responses={404: {"model": ErrorEnvelope}, 409: {"model": ErrorEnvelope}},
)
async def start_model_now(dir_name: str, manager: Manager) -> StartResponse:
    """Run a ``scheduled`` job now, outside the download hours (D31).

    Only a job that waits for the window can be started this way; it then
    runs to its end whatever the clock says.
    """
    safe = _require_dir_name(dir_name)
    state_file = _state_file_by_name(manager.settings.config_dir, safe)
    state = read_job_state(state_file)
    if state is None:
        raise HTTPException(status_code=404, detail=f"no scheduled job exists for {safe}")
    try:
        state = await manager.start_now(state.repo_id)
    except (JobError, InvalidRepoId) as exc:
        code = 409 if isinstance(exc, JobError) else 422
        raise HTTPException(status_code=code, detail=str(exc)) from exc
    return StartResponse(
        repo_id=state.repo_id, dir_name=model_dir_name(state.repo_id), status=state.status
    )


@router.delete(
    "/models/{dir_name}",
    response_model=DeleteResponse,
    responses={
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
    },
)
async def delete_model(dir_name: str, manager: Manager, settings: AppSettings) -> DeleteResponse:
    """Remove an entry and its job state: incomplete or complete (M2).

    This is the owner's explicit action (rule 4), which is why a finished
    archive may be deleted too. A model with a running job is 409: cancel it
    first. A symlinked entry loses the link itself, never its target (rule 1).
    """
    safe = _require_dir_name(dir_name)
    model_dir = settings.models_root / safe
    if not (model_dir.exists() or model_dir.is_symlink()):
        raise HTTPException(status_code=404, detail=f"no model directory named {dir_name!r}")
    if manager.running_for_dir(safe):
        raise HTTPException(status_code=409, detail=f"a job is running for {safe}; cancel it first")
    deleted: Literal["incomplete", "complete"] = "incomplete"
    if not model_dir.is_symlink() and read_manifest(model_dir) is not None:
        deleted = "complete"
    if model_dir.is_symlink():
        model_dir.unlink()  # the link itself, never its target (rule 1)
    else:
        shutil.rmtree(model_dir)
    _state_file_by_name(settings.config_dir, safe).unlink(missing_ok=True)
    delete_edits(settings.config_dir, safe)
    delete_update(settings.config_dir, safe)
    remove_detail_cache(settings.config_dir, safe)
    return DeleteResponse(dir_name=safe, deleted=deleted)


@router.put(
    "/models/{dir_name}/edits",
    response_model=EditsResponse,
    responses={404: {"model": ErrorEnvelope}, 422: {"model": ErrorEnvelope}},
)
async def put_model_edits(
    dir_name: str, body: EditsPutRequest, settings: AppSettings
) -> EditsResponse:
    """Save the owner's answers for the §4 fields of one archived model (D26).

    The model directory is only read, never written: the manifest is the
    source of truth (rule 2) and a finished archive does not change (rule 4).
    The answers go to one JSON file under ``/config/edits``, and the read
    paths overlay them on the derived values.
    """
    safe = _require_archived(settings, dir_name)
    edits = UserEdits(
        format=body.format,
        quantization=body.quantization,
        runtime=body.runtime,
        license=body.license,
        parameter_count=body.parameter_count,
        tags=body.tags,
    )
    write_edits(settings.config_dir, safe, edits)
    logger.info(
        "edits saved: model=%s, fields=%s",
        safe,
        ",".join(edits.edited_fields()) or "none",
    )
    return EditsResponse(edits=edits, edited_fields=edits.edited_fields())


@router.delete(
    "/models/{dir_name}/edits",
    response_model=EditsResponse,
    responses={404: {"model": ErrorEnvelope}},
)
async def delete_model_edits(dir_name: str, settings: AppSettings) -> EditsResponse:
    """Drop the owner's answers; idempotent when there are none (D26).

    Deleting the edits never touches the model directory, and deleting a
    model deletes its edits file with it.
    """
    safe = _require_archived(settings, dir_name)
    delete_edits(settings.config_dir, safe)
    edits = UserEdits()
    logger.info("edits reset: model=%s", safe)
    return EditsResponse(edits=edits, edited_fields=edits.edited_fields())


@router.post(
    "/models/{dir_name}/update",
    status_code=status.HTTP_202_ACCEPTED,
    response_model=StartResponse,
    responses={
        404: {"model": ErrorEnvelope},
        409: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
    },
)
async def update_model(dir_name: str, body: UpdateRequest, manager: Manager) -> StartResponse:
    """Update a finished archive explicitly (M2, D6).

    The repository id comes from the directory's manifest, never from the body,
    so nothing is updated by accident. Files that disappeared upstream stay on
    disk; the new manifest is written last, atomically, as always.
    """
    safe = _require_dir_name(dir_name)
    revision = body.revision if body.revision is not None else "main"
    try:
        state = await manager.start_update(safe, revision, body.selected_files)
    except (JobError, HubError, InvalidRepoId) as exc:
        raise _translate(exc) from exc
    return StartResponse(
        repo_id=state.repo_id, dir_name=model_dir_name(state.repo_id), status=state.status
    )


@router.post(
    "/models/{dir_name}/verify",
    response_model=VerifyResponse,
    responses={404: {"model": ErrorEnvelope}, 501: {"model": ErrorEnvelope}},
)
async def verify_model(dir_name: str, settings: AppSettings) -> VerifyResponse:
    """Re-hash a complete model against its manifest (``archive/verify``).

    The verify module is a parallel M1 deliverable; the import stays
    defensive so a tree where it is still missing answers 501 instead of
    guessing. The report is the verify module's own Pydantic result.
    """
    safe = _require_dir_name(dir_name)
    model_dir = settings.models_root / safe
    if not model_dir.is_dir() or model_dir.is_symlink():
        raise HTTPException(status_code=404, detail=f"no model directory named {dir_name!r}")
    try:
        from hugging_raid.archive.verify import verify_directory
    except ImportError:
        raise HTTPException(
            status_code=501,
            detail="verify is not wired yet: archive/verify arrives with the rest of M1",
        ) from None
    result = await asyncio.to_thread(verify_directory, model_dir)
    report = result.model_dump() if isinstance(result, BaseModel) else {"result": str(result)}
    return VerifyResponse(dir_name=safe, report=report)


# --------------------------------------------------------------------- helpers


@dataclass(frozen=True)
class ParsedInput:
    """What step 1 reduced the owner's input to."""

    repo_id: str
    revision: str


def _safe_dir_name(dir_name: str) -> str | None:
    """*dir_name* when it can name a model directory, else None (a 404, not a path)."""
    try:
        return validate_model_dir_name(dir_name)
    except InvalidModelDirName:
        return None


def _require_dir_name(dir_name: str) -> str:
    """``_safe_dir_name`` as an endpoint guard: anything unsafe is a 404."""
    safe = _safe_dir_name(dir_name)
    if safe is None:
        raise HTTPException(status_code=404, detail=f"no model directory named {dir_name!r}")
    return safe


def _require_archived(settings: Settings, dir_name: str) -> str:
    """The safe name of an archived model, or a 404 for anything else.

    Only a readable manifest that says ``"state": "complete"`` is archived
    (MILESTONES.md §3), so an edit can never attach itself to a directory
    that is in progress or incomplete.
    """
    safe = _require_dir_name(dir_name)
    model_dir = settings.models_root / safe
    if not model_dir.is_dir() or model_dir.is_symlink():
        raise HTTPException(status_code=404, detail=f"no model directory named {dir_name!r}")
    if read_manifest(model_dir) is None:
        raise HTTPException(status_code=404, detail=f"{safe} is not an archived model")
    return safe


def _attach_waiting_job(
    detail: ModelDetail, config_dir: Path, dir_name: str, manager: JobManager
) -> None:
    """Ride a job that waits for the download hours along on a complete archive.

    A finished archive's Detail is answered from the scan's copy (D29), which
    knows nothing of jobs. A job of it that is ``scheduled`` or ``suspended``
    (an Update, D31) must still be seen: the row says so and offers Resume.
    """
    state = read_job_state(_state_file_by_name(config_dir, dir_name))
    if state is None or state.status not in WAITING_STATUSES:
        return
    detail.job_status = state.status
    view = manager.job_view(state.repo_id)
    if view is not None:
        detail.job = JobView(**asdict(view))


def _state_file_by_name(config_dir: Path, dir_name: str) -> Path:
    """The job state file of the entry called *dir_name*, reached by name."""
    return jobs_dir(config_dir) / (dir_name + JOB_STATE_SUFFIX)


def _fill_derived(card: ModelCard, manifest: Manifest, classification: Classification) -> None:
    """Fill the §4 fields one payload derives from a manifest, on this read.

    The labels are derived again on every scan and stored nowhere but the
    scan's copy of this model (D7, D29). ``unknown`` is normalized to an empty
    list so the UI can show one placeholder for "no signal" and "not archived
    yet".
    """
    card.format = [label for label in classification.format if label != UNKNOWN]
    card.quantization = [label for label in classification.quantization if label != UNKNOWN]
    card.runtime = [label for label in classification.runtime if label != UNKNOWN]
    card.license = manifest.hub.license
    card.tags = list(manifest.hub.tags)
    card.parameter_count = _parameter_count(manifest.hub)


def _apply_edits(card: ModelCard, config_dir: Path, dir_name: str) -> None:
    """Overlay the owner's edits (D26) on the values this read derived.

    Only a set field wins; an explicit empty list is a set field, so it means
    "show as unknown". Nothing under the model directory is read or written
    differently: the manifest and the files stay exactly as they were.
    """
    edits = read_edits(config_dir, dir_name)
    if edits is None:
        return
    card.edits = edits
    card.edited_fields = edits.edited_fields()
    if edits.format is not None:
        card.format = list(edits.format)
    if edits.quantization is not None:
        card.quantization = list(edits.quantization)
    if edits.runtime is not None:
        card.runtime = list(edits.runtime)
    if edits.license is not None:
        card.license = edits.license
    if edits.parameter_count is not None:
        card.parameter_count = edits.parameter_count
    if edits.tags is not None:
        card.tags = list(edits.tags)


def _parameter_count(hub: HubBlock) -> int | None:
    """The parameter count the Hub reported, summed over the safetensors dtypes.

    Archives made before 2026-11-25 have an empty card, so they report None;
    the same is true of a repository without a safetensors summary.
    """
    safetensors = hub.card.get("safetensors")
    if not isinstance(safetensors, dict):
        return None
    parameters = safetensors.get("parameters")
    if not isinstance(parameters, dict) or not parameters:
        return None
    counts = [
        value
        for value in parameters.values()
        if isinstance(value, int) and not isinstance(value, bool)
    ]
    return sum(counts) if counts else None


#: Worker refusals to their HTTP status, subclasses first so isinstance wins.
_JOB_ERROR_STATUS: list[tuple[type[JobError], int]] = [
    (JobNotFound, 404),
    (NotACompleteArchive, 409),
    (ManifestNameConflict, 422),
    (InvalidSelection, 422),
    (DirectoryCollision, 409),
    (AlreadyArchived, 409),
    (JobAlreadyRunning, 409),
    (CheckAlreadyRunning, 409),
    (FreeSpaceUnavailable, 503),
    (ClientUnavailable, 503),
    (NotEnoughSpace, 507),
    (JobError, 400),
]


def _translate(exc: Exception) -> HTTPException:
    """One place that maps worker and Hub failures onto the error envelope."""
    if isinstance(exc, InvalidModelDirName):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, InvalidRepoId):
        return HTTPException(status_code=422, detail=str(exc))
    if isinstance(exc, RepoNotFound):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, AccessDenied):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, HubError):
        # RateLimited, HubServerError, NetworkError: worth retrying later.
        return HTTPException(status_code=502, detail=f"the Hub could not be reached: {exc}")
    for kind, code in _JOB_ERROR_STATUS:
        if isinstance(exc, kind):
            return HTTPException(status_code=code, detail=str(exc))
    return HTTPException(status_code=400, detail=str(exc))


def parse_input(raw: str, default_revision: str = "main") -> ParsedInput:
    """Step 1 of section 5: what the owner pasted, as a repository id and a revision.

    ``hub.parse`` owns this; the import is defensive, so a tree that is
    mid-work falls back to a minimal local parse of the three M1 forms (a
    bare ``org/name``, a ``huggingface.co`` URL, an ``hf://`` URI). Raises
    ``InvalidRepoId`` whatever did the parsing.
    """
    try:
        from hugging_raid.hub.parse import parse_repo_input
    except ImportError:
        return _minimal_parse(raw, default_revision)
    try:
        parsed = parse_repo_input(raw)
    except ValueError as exc:  # RepoInputError is, and stays, a ValueError
        raise InvalidRepoId(str(exc)) from exc
    return ParsedInput(repo_id=parsed.repo_id, revision=parsed.revision or default_revision)


def _minimal_parse(text: str, default_revision: str) -> ParsedInput:
    """The three M1 input forms, without pretending to be the real parser."""
    stripped = text.strip()
    if stripped.startswith(("http://", "https://")):
        parsed = urlparse(stripped)
        host = parsed.netloc.lower().removeprefix("www.")
        if host not in ("huggingface.co", "hf.co"):
            raise InvalidRepoId(f"{stripped!r} is not a huggingface.co URL")
        parts = [part for part in parsed.path.split("/") if part]
    elif stripped.startswith("hf://"):
        parts = [part for part in stripped.removeprefix("hf://").split("/") if part]
    else:
        parts = [part for part in stripped.split("/") if part]
    if len(parts) < 2:
        raise InvalidRepoId(f"{stripped!r} is not a repository id or a Hub URL")
    return ParsedInput(repo_id=validate_repo_id("/".join(parts[:2])), revision=default_revision)
