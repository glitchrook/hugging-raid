"""The job worker: the nine steps of MILESTONES.md section 5, in one asyncio task.

Jobs run as tasks inside the backend process (AGENTS.md, rule 11). The worker
owns the model directories of the archive root: nothing else creates one
(MILESTONES.md section 3). Every Hub call goes through the ``HubClient``
protocol of ``hub/contract.py``; the real client is constructed lazily, so
importing this module (and ``main``) has no side effects and no Hub dependency.

The nine steps, and where they live:

1. parse the input — the API layer (``api/routes.py``) turns user input into a
   repository id before it reaches the worker;
2. resolve — ``prepare``/``start`` ask the client for the pinned commit sha;
3. list — the same call; a repository containing a file named
   ``hugging-raid.manifest.json`` is refused here, before any download;
4. choose — ``start`` takes the owner's file selection (None means all);
5. check — free space on the archive root plus a margin, before the model
   directory exists;
6. download — one client call per selected file, retried with backoff on 429,
   5xx and network failures; 401, 403 and 404 fail at once. Up to
   ``download_workers`` files are in flight at once; when one fails for good,
   no new file starts and the ones in flight finish;
7. hash — a chunked local SHA-256 right after the file, cached in job state
   keyed by path, size and mtime so a restart hashes nothing twice;
8. gate — every selected file exists, is a real file of the expected size
   (never a symlink, AGENTS.md rule 1) and has a locally computed hash;
9. manifest — written last (rule 2), then the job state is removed.

**Persistence rhythm.** The frozen ``JobState`` schema has no field for
byte-level progress, so per-byte progress lives in memory
(``JobManager.job_view`` exposes it) and the state file is written at every
*status transition* — a file turning ``downloaded`` or ``done``, a failure, a
cancellation — which are the only moments a restart can act on anyway. That
keeps progress across a restart without thrashing the disk on every chunk.

A failed or paused job never leaves a manifest: the model stays
``incomplete``, keeps its partial files and job state, and is resumable.

**The update check (M5).** ``check_updates`` is not a job: one task, no job
state, no model directory, no entry in the job registry. It asks the Hub for
each complete archive's current revision, sequentially with half a second
between calls, and writes one record per model under ``/config/updates``
(D28). A failure keeps the previous answer, and a running archive job skips
its model.
"""

from __future__ import annotations

import asyncio
import functools
import hashlib
import importlib
import logging
import shutil
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Final, Literal, Protocol, cast

import hugging_raid
from hugging_raid.archive.detail_cache import ensure_incomplete_copy, refresh_detail_cache
from hugging_raid.archive.download_hours import (
    DownloadHours,
    download_hours_path,
    local_zone,
    read_download_hours,
)
from hugging_raid.archive.manifest import (
    MANIFEST_NAME,
    ArchivedFile,
    Manifest,
    ToolBlock,
    UpstreamFile,
    now_utc_iso,
    read_manifest,
    write_manifest,
)
from hugging_raid.archive.paths import (
    InvalidRepoId,
    model_dir_name,
    validate_model_dir_name,
    validate_repo_id,
)
from hugging_raid.archive.scanner import scan_library
from hugging_raid.archive.updates import (
    UpdateRecord,
    UpdateStatus,
    now_utc_z,
    read_update,
    write_update,
)
from hugging_raid.hub.contract import (
    HubClient,
    HubError,
    HubSearchResult,
    HubUnreachable,
    ProgressCallback,
    RateLimited,
    RepositoryDescription,
    RepositoryGone,
)
from hugging_raid.jobs.state import (
    JOB_STATE_SUFFIX,
    WAITING_STATUSES,
    HashCacheEntry,
    JobFile,
    JobState,
    JobStatusName,
    SelectedFile,
    jobs_dir,
    new_job_state,
    read_job_state,
    remove_job_state,
    state_path,
    write_job_state,
)
from hugging_raid.logging_setup import redact_tokens
from hugging_raid.settings import Settings

#: The space check refuses when needed bytes plus this margin do not fit
#: (MILESTONES.md section 5, step 5). One gibibyte flat...
SPACE_MARGIN_BYTES: Final = 1024**3
#: ...plus this share of the archive job itself.
SPACE_MARGIN_RATIO: Final = 0.05
#: One file gets this many download attempts in total (step 6).
MAX_ATTEMPTS: Final = 5
#: The backoff between attempts: 1, 2, 4, 8 seconds.
BACKOFF_SECONDS: Final = (1.0, 2.0, 4.0, 8.0)
#: How long shutdown waits for running jobs to notice the cancel flag.
SHUTDOWN_GRACE_SECONDS: Final = 5.0
#: How much of a file is read at once when hashing it.
_HASH_CHUNK: Final = 1024 * 1024
#: The pause between two Hub calls of one update check (M5).
CHECK_PAUSE_SECONDS: Final = 0.5
#: How often the clock is consulted for the download hours (D31) when no
#: boundary of the window is near. A boundary is met to the second: the wait
#: is cut short at the window's next edge, and never lasts less than a second.
SCHEDULE_TICK_SECONDS: Final = 60.0
SCHEDULE_MIN_SLEEP_SECONDS: Final = 1.0
#: The clock, injectable so tests sit inside or outside the window.
Clock = Callable[[], datetime]

logger = logging.getLogger(__name__)


def _system_clock() -> datetime:
    """The clock, with its zone: what the download hours are read against."""
    return datetime.now().astimezone()


def _aware_clock(clock: Clock) -> Clock:
    def now() -> datetime:
        moment = clock()
        return moment if moment.tzinfo is not None else moment.astimezone()

    return now


def _short_revision(revision: str) -> str:
    """The revision as the console shows it: the first twelve characters."""
    return revision[:12]


def _job_kind(state: JobState) -> str:
    """``update`` or ``archive``, the kind of line a job writes."""
    return "update" if state.is_update else "archive"


def _files_arrived(state: JobState) -> int:
    """The selected files whose bytes are on disk, hashed or not yet."""
    return sum(1 for entry in state.selected_files if entry.status in ("downloaded", "done"))


def _files_done(state: JobState) -> int:
    """How many selected files are already complete."""
    return sum(1 for entry in state.selected_files if entry.status == "done")


def _selected_bytes(state: JobState) -> int:
    """The size of the job's current file selection."""
    return sum(entry.expected_size for entry in state.selected_files)


class JobError(Exception):
    """A refusal the API turns into an error envelope with a clear message."""


class ManifestNameConflict(JobError):
    """The repository itself contains a file named hugging-raid.manifest.json."""


class DirectoryCollision(JobError):
    """The model directory name is taken by a different repository."""


class AlreadyArchived(JobError):
    """This repository already has a readable manifest; never a second directory."""


class NotACompleteArchive(JobError):
    """Update was asked for a directory that is not a finished archive."""


class JobAlreadyRunning(JobError):
    """One job per repository at a time."""


class NotEnoughSpace(JobError):
    """The archive root does not have room for the selection plus the margin."""


class InvalidSelection(JobError):
    """The file selection does not name files of this repository, or names none."""


class ClientUnavailable(JobError):
    """The real Hub client could not be constructed."""


class JobNotFound(JobError):
    """No job state and no running task for this repository."""


class CheckAlreadyRunning(JobError):
    """One update check at a time (M5)."""


class FreeSpaceUnavailable(JobError):
    """Free space on the archive root cannot be read right now."""


class JobCancelled(Exception):
    """Raised inside the progress hook to stop a download the owner cancelled."""


class DiskUsage(Protocol):
    """What the space check needs from a file system."""

    @property
    def free(self) -> int: ...

    @property
    def total(self) -> int: ...


#: Injectable sleep, so tests run without waiting through backoffs.
Sleeper = Callable[[float], Awaitable[None]]
#: Injectable free-space probe, so tests can pretend a full disk.
DiskUsageProbe = Callable[[Path], DiskUsage]


@dataclass
class PrepareResult:
    """What ``prepare`` resolved, plus the already-archived signal."""

    description: RepositoryDescription
    already_archived: bool
    #: The revision the complete archive is pinned at, when it is archived.
    archived_revision: str | None = None


@dataclass
class JobProgress:
    """Byte-level progress of one running job, in memory only."""

    # Every file in flight: its path, the bytes reported so far and its size.
    # Several download at once (``download_workers``), so there is not one
    # current file; the fields below name the first of them in selection order.'''
    in_flight: dict[str, list[int]] = field(default_factory=dict)
    files_done: int = 0
    files_total: int = 0

    def started(self, path: str, total: int) -> None:
        self.in_flight[path] = [0, total]

    def advanced(self, path: str, delta: int, total: int) -> None:
        """Count *delta* bytes for *path*; the file must have been started."""
        count = self.in_flight[path]
        count[0] += delta
        if total > 0:
            count[1] = total

    def finished(self, path: str) -> None:
        self.in_flight.pop(path, None)

    @property
    def current_file(self) -> str | None:
        return next(iter(self.in_flight), None)

    @property
    def current_file_bytes(self) -> int:
        return self._of_first(0)

    @property
    def current_file_total(self) -> int:
        return self._of_first(1)

    def _of_first(self, index: int) -> int:
        counts = next(iter(self.in_flight.values()), None)
        return 0 if counts is None else counts[index]

    @property
    def in_flight_bytes(self) -> int:
        """The bytes reported so far of every file still downloading."""
        return sum(counts[0] for counts in self.in_flight.values())


@dataclass
class JobView:
    """The state of one job as the API shows it, live or from disk.

    ``requested_revision``, ``revision``, ``is_update`` and ``selected_files``
    come from the persisted job state, so a retry can re-request exactly what
    the job was started with (M4-6). While a job runs without a state file they
    are unknown and read ``None``, ``None``, ``False`` and ``[]``.
    """

    repo_id: str
    dir_name: str
    status: JobStatusName
    error: str | None
    running: bool
    files_done: int
    files_total: int
    #: Finished files' sizes plus the current file's bytes, over the selected total.
    bytes_done: int
    bytes_total: int
    current_file: str | None = None
    current_file_bytes: int = 0
    current_file_total: int = 0
    files: list[JobFile] = field(default_factory=list)
    #: The revision the owner asked for (a branch or tag name), from the state.
    requested_revision: str | None = None
    #: The resolved full commit SHA, from the state.
    revision: str | None = None
    #: True for a job that rewrites an already complete archive (M2 Update).
    is_update: bool = False
    #: The selected files' paths, exactly what a retry sends back.
    selected_files: list[str] = field(default_factory=list)
    #: True for a job started with "Start now" (D31): it runs outside the
    #: download hours until it ends.
    override_schedule: bool = False


@dataclass
class CheckProgress:
    """The state of one update check, as the API polls it (M5).

    ``done`` counts every model the check has finished with, a failure
    included; ``failures`` counts the ones whose answer was gone, rate
    limited or unreachable. A check is not a job: it never appears in the
    dock and has no event stream.
    """

    running: bool
    done: int
    total: int
    failures: int


def _sha256_file(path: Path) -> str:
    """The SHA-256 of *path*, computed locally in chunks (D4)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(_HASH_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _hub_version() -> str:
    """The installed version of the Hub library, without importing it (rule 6)."""
    try:
        return version("huggingface_hub")
    except PackageNotFoundError:  # pragma: no cover - the pin makes this unlikely
        return "unknown"


def _disk_usage_of(path: Path) -> DiskUsage:
    """Free space at *path*. Raises OSError when it cannot be read."""
    return shutil.disk_usage(path)


def _kept_failure(
    manifest: Manifest, previous: UpdateRecord | None, status: UpdateStatus, error: str
) -> UpdateRecord:
    """The record of one failed check: the failure, plus the previous answer.

    A failure never erases what the last successful check knew (D28): the
    upstream revision and the Hub facts stay as they were, ``checked_at``
    moves on, and ``error`` is the one machine-readable reason. With no
    previous record every kept field is None.
    """
    return UpdateRecord(
        status=status,
        checked_at=now_utc_z(),
        requested_revision=manifest.requested_revision,
        upstream_revision=None if previous is None else previous.upstream_revision,
        downloads=None if previous is None else previous.downloads,
        likes=None if previous is None else previous.likes,
        created_at=None if previous is None else previous.created_at,
        last_modified=None if previous is None else previous.last_modified,
        error=error,
    )


def real_client_factory(hf_home: Path) -> Callable[[], HubClient]:
    """A lazy factory for the real Hub client, for ``create_app``.

    The client module is imported only when a job first needs it, so importing
    ``hugging_raid.main`` never touches the Hub library. Two seams are tried,
    in order: ``make_hub_client(hf_home)``, then the ``RealHubClient`` class
    itself (what ``hub/client.py`` exposes today).
    """

    def build() -> HubClient:
        try:
            module = importlib.import_module("hugging_raid.hub.client")
        except ImportError as exc:
            raise ClientUnavailable(
                "the real Hub client (hugging_raid.hub.client) is not available yet"
            ) from exc
        maker = getattr(module, "make_hub_client", None)
        if callable(maker):
            return cast(HubClient, maker(hf_home))
        client_class = getattr(module, "RealHubClient", None)
        if isinstance(client_class, type):
            return cast(HubClient, client_class(hf_home))
        raise ClientUnavailable(  # pragma: no cover - depends on another agent's module
            "hugging_raid.hub.client exposes neither make_hub_client nor RealHubClient"
        )

    return build


#: Maximum starting offset accepted for Hub search pagination.
MAX_SEARCH_OFFSET: Final = 500


@dataclass(frozen=True)
class SearchPage:
    """One page of Hub search results plus whether another page exists."""

    models: list[HubSearchResult]
    has_more: bool


class JobManager:
    """The registry of archive jobs: one task per repository, at most.

    Owned by ``create_app`` and stored on ``app.state``. Everything the app
    does to the archive goes through here, so the "one job per repo" rule and
    the "only the worker creates model directories" rule have one keeper.
    """

    def __init__(
        self,
        settings: Settings,
        client_factory: Callable[[], HubClient],
        *,
        sleeper: Sleeper | None = None,
        disk_usage: DiskUsageProbe | None = None,
        clock: Clock | None = None,
    ) -> None:
        self.settings = settings
        # A test's clock may answer a naive time: it is read as the system's.
        self._clock: Clock = _aware_clock(clock) if clock is not None else _system_clock
        self._zone = local_zone()[0]
        self._client_factory = client_factory
        self._client: HubClient | None = None
        self._sleeper: Sleeper = sleeper if sleeper is not None else asyncio.sleep
        self._disk_usage: DiskUsageProbe = disk_usage if disk_usage is not None else _disk_usage_of
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._progress: dict[str, JobProgress] = {}
        self._cancel_requested: set[str] = set()
        # The status a stop in flight ends with, when it is not ``paused``:
        # ``suspended`` when the download hours ended under a running job.
        self._stop_as: dict[str, JobStatusName] = {}
        # Jobs whose manifest is written and whose state file is gone, while
        # their task still refreshes the library's copy: not a job any more.
        self._completing: set[str] = set()
        # Counts the aborts, so a download stopped by another job's pause is
        # told apart from a failure.
        self._abort_generation = 0
        self._check_task: asyncio.Task[None] | None = None
        self._check_done = 0
        self._check_total = 0
        self._check_failures = 0
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ prepare

    async def prepare(self, repo_id: str, revision: str = "main") -> PrepareResult:
        """Steps 1 to 3 and the collision check, without downloading anything."""
        description, already_archived, archived_revision = await self._checked_description(
            repo_id, revision
        )
        logger.info(
            "hub prepare: repository=%s, revision=%s, files=%d, bytes=%d",
            repo_id,
            _short_revision(description.sha),
            len(description.files),
            sum(file.size for file in description.files),
        )
        return PrepareResult(
            description=description,
            already_archived=already_archived,
            archived_revision=archived_revision,
        )

    # ------------------------------------------------------------------ search

    async def search(self, query: str, limit: int, offset: int = 0) -> SearchPage:
        """Search the Hub for models, through the same client as the jobs."""
        started = time.monotonic()
        fetch_limit = offset + limit + 1
        found = list(await asyncio.to_thread(self._get_client().search, query, fetch_limit))
        page = found[offset : offset + limit]
        has_more = len(found) > offset + limit and offset + limit < MAX_SEARCH_OFFSET
        logger.info(
            "hub search: query=%s, results=%d, duration=%.3fs",
            query,
            len(page),
            time.monotonic() - started,
        )
        return SearchPage(models=page, has_more=has_more)

    # ------------------------------------------------------------- free space

    def storage_space(self) -> tuple[int, int]:
        """Bytes free on the archive root, and its size: the space check's probe.

        Read together, as one question to the file system, for the bar that
        shows what the archived models take of the disk (owner, 2026-12-11).
        """
        try:
            disk = self._disk_usage(self.settings.models_root)
            return disk.free, disk.total
        except OSError as exc:
            raise FreeSpaceUnavailable(
                f"free space on the archive root cannot be read: {exc}"
            ) from exc

    def free_space(self) -> int:
        """Bytes free on the archive root, the same probe the space check uses."""
        return self.storage_space()[0]

    # -------------------------------------------------------------------- start

    async def start(
        self, repo_id: str, revision: str = "main", selected_files: list[str] | None = None
    ) -> JobState:
        """Steps 2 to 6: resolve, refuse or resume, check space, create, spawn."""
        async with self._lock:
            description, already_archived, _ = await self._checked_description(repo_id, revision)
            if already_archived:
                raise AlreadyArchived(
                    f"{repo_id} is already archived; update it or delete it instead"
                )
            self._refuse_when_busy(repo_id)
            try:
                state = new_job_state(
                    repo_id=repo_id,
                    requested_revision=revision,
                    revision=description.sha,
                    upstream=[
                        UpstreamFile(path=file.path, size=file.size) for file in description.files
                    ],
                    hub=description.hub,
                    selected=selected_files,
                )
            except ValueError as exc:
                raise InvalidSelection(str(exc)) from exc
            if not state.selected_files:
                raise InvalidSelection("no files were selected; choose at least one")
            self._carry_over_resume(state)
            self._check_space(state)
            model_dir = self.settings.models_root / model_dir_name(repo_id)
            try:
                # Step 6, first half: only the worker creates a model directory.
                model_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise JobError(f"the model directory cannot be created: {exc}") from exc
            self._persist(state)
            # The library knows this model from now on, before its directory exists
            # (D29): its row needs no scan of the archive root.
            ensure_incomplete_copy(self.settings.config_dir, model_dir_name(repo_id))
            self._launch(repo_id, state)
            return state

    # ------------------------------------------------------------------ update

    async def start_update(
        self,
        dir_name: str,
        revision: str = "main",
        selected_files: list[str] | None = None,
    ) -> JobState:
        """M2 Update: rewrite a complete archive at a new revision, explicitly.

        The repository id comes from the manifest in that directory, never from
        the caller's body. The job runs in the existing directory; files that
        disappeared upstream are never deleted (D14); the state file is written
        before anything is touched, so a restart resumes it like any job; the
        new manifest is written last, atomically, like any archive.
        """
        async with self._lock:
            validate_model_dir_name(dir_name)
            model_dir = self.settings.models_root / dir_name
            if not (model_dir.exists() or model_dir.is_symlink()):
                raise JobNotFound(f"no model directory named {dir_name!r}")
            manifest = read_manifest(model_dir)
            if manifest is None or model_dir.is_symlink():
                raise NotACompleteArchive(
                    f"{dir_name} is not a complete archive; resume or delete it instead"
                )
            repo_id = manifest.repo_id
            description, _, _ = await self._checked_description(repo_id, revision)
            self._refuse_when_busy(repo_id)
            try:
                state = new_job_state(
                    repo_id=repo_id,
                    requested_revision=revision,
                    revision=description.sha,
                    upstream=[
                        UpstreamFile(path=file.path, size=file.size) for file in description.files
                    ],
                    hub=description.hub,
                    selected=selected_files,
                    is_update=True,
                )
            except ValueError as exc:
                raise InvalidSelection(str(exc)) from exc
            if not state.selected_files:
                raise InvalidSelection("no files were selected; choose at least one")
            self._carry_over_resume(state)
            self._check_space(state)
            # The directory already exists and its old manifest is the truth
            # until the new one is written: nothing but the state file is
            # touched here, before the task starts downloading.
            self._persist(state)
            # The library knows this model from now on, before its directory exists
            # (D29): its row needs no scan of the archive root.
            ensure_incomplete_copy(self.settings.config_dir, model_dir_name(repo_id))
            self._launch(repo_id, state)
            return state

    # ------------------------------------------------------------------- cancel

    async def cancel(self, repo_id: str) -> Literal["cancelling", "paused", "failed"]:
        """Stop the job for *repo_id*. A running task stops at its next progress tick.

        A job that waits for the download hours has nothing to stop: it becomes
        ``paused`` on the spot, and only the owner resumes it (D31).
        """
        task = self._tasks.get(repo_id)
        if task is not None and not task.done():
            self._stop_as[repo_id] = "paused"
            self._cancel_requested.add(repo_id)
            self._abort_downloads()
            return "cancelling"
        state = read_job_state(state_path(self.settings.config_dir, repo_id))
        if state is None:
            raise JobNotFound(f"no job exists for {repo_id}")
        if state.status in WAITING_STATUSES:
            state.status = "paused"
            state.error = "paused by the owner"
            state.override_schedule = False
            self._persist(state)
            logger.warning(
                "%s job paused while it waited for the download hours: repository=%s",
                _job_kind(state),
                repo_id,
            )
            return "paused"
        if state.status == "in_progress":
            # A crashed job nobody resumed: the owner still gets to cancel it.
            state.status = "paused"
            state.error = "paused before the job was resumed"
            self._persist(state)
            logger.warning(
                "%s job cancelled: repository=%s, revision=%s, files done=%d, files total=%d",
                _job_kind(state),
                repo_id,
                _short_revision(state.revision),
                _files_done(state),
                len(state.selected_files),
            )
        # ``in_progress`` and the waiting statuses were turned into ``paused``
        # above, so what is left is paused or failed.
        return "failed" if state.status == "failed" else "paused"

    # -------------------------------------------------------------------- views

    def _abort_downloads(self) -> None:
        """Stop the files in flight, not only the next ones (see the client)."""
        self._abort_generation += 1
        try:
            client = self._get_client()
        except Exception:
            return
        try:
            client.abort_downloads()
        except Exception:
            logger.warning("the downloads in flight could not be stopped", exc_info=True)

    def is_running(self, repo_id: str) -> bool:
        """Is a live task working on *repo_id* right now?"""
        task = self._tasks.get(repo_id)
        return task is not None and not task.done()

    def running_for_dir(self, dir_name: str) -> bool:
        """Is a live task working on the model directory called *dir_name*?"""
        return any(
            self.is_running(repo_id) and model_dir_name(repo_id) == dir_name
            for repo_id in self._tasks
        )

    def job_view(self, repo_id: str) -> JobView | None:
        """One job as the API shows it: live progress when running, disk state otherwise.

        The revision and selection fields come from the state file; while a job
        runs without one they are unknown (see ``JobView``).
        """
        state = read_job_state(state_path(self.settings.config_dir, repo_id))
        running = self.is_running(repo_id)
        progress = self._progress.get(repo_id)
        if state is None and (not running or repo_id in self._completing):
            # The manifest is written and the state file removed: the task
            # only keeps the library's copy current, and the model is archived.
            return None
        requested_revision: str | None = None
        revision: str | None = None
        is_update = False
        override_schedule = False
        selected_files: list[str] = []
        if state is not None:
            files_total = len(state.selected_files)
            files_done = sum(1 for entry in state.selected_files if entry.status == "done")
            bytes_total = sum(entry.expected_size for entry in state.selected_files)
            bytes_done = sum(
                entry.expected_size for entry in state.selected_files if entry.status == "done"
            )
            # Read off the live progress: a file is in flight from the moment
            # its download starts until it has arrived, and its bytes are the
            # hook's count. A file that has arrived reads as complete here.
            arriving = progress.in_flight if progress is not None else {}
            files = [
                JobFile(
                    **entry.model_dump(),
                    in_flight=entry.path in arriving,
                    received=(
                        arriving[entry.path][0]
                        if entry.path in arriving
                        else entry.expected_size
                        if entry.status in ("downloaded", "done")
                        else 0
                    ),
                )
                for entry in state.selected_files
            ]
            requested_revision = state.requested_revision
            revision = state.revision
            is_update = state.is_update
            override_schedule = state.override_schedule
            selected_files = [entry.path for entry in state.selected_files]
        elif progress is not None:
            files_total, files_done = progress.files_total, progress.files_done
            bytes_total, bytes_done = 0, 0
            files = []
        else:
            files_total, files_done = 0, 0
            bytes_total, bytes_done = 0, 0
            files = []
        status: JobStatusName = "in_progress" if running or state is None else state.status
        error = None if state is None else state.error
        view = JobView(
            repo_id=repo_id,
            dir_name=model_dir_name(repo_id),
            status=status,
            error=error,
            running=running,
            files_done=files_done,
            files_total=files_total,
            bytes_done=bytes_done,
            bytes_total=bytes_total,
            files=files,
            requested_revision=requested_revision,
            revision=revision,
            is_update=is_update,
            selected_files=selected_files,
            override_schedule=override_schedule,
        )
        if running and progress is not None:
            view.current_file = progress.current_file
            view.current_file_bytes = progress.current_file_bytes
            view.current_file_total = progress.current_file_total
            if progress.current_file is not None and not self._current_file_is_done(
                state, progress.current_file
            ):
                # The current file's bytes are counted only while it is not yet
                # a finished file, so a file never counts twice.
                view.bytes_done += progress.in_flight_bytes
        return view

    def _current_file_is_done(self, state: JobState | None, current_file: str) -> bool:
        """Is the file the progress hook last named already recorded as done?"""
        if state is None:
            return False
        return any(
            entry.path == current_file and entry.status == "done" for entry in state.selected_files
        )

    # ------------------------------------------------------------------- check

    async def check_updates(self, dir_names: list[str] | None = None) -> int:
        """Queue one upstream check of every complete archive, or the named ones.

        One in-process task, the same mechanism the archive jobs use (rule 11):
        no new process, no new service, and no entry in the job registry — the
        UI polls ``check_progress`` instead of listening to a stream. The Hub
        is asked sequentially, half a second between calls, and nothing under
        the models root is ever written (D28). Returns the number of models
        queued; a model whose job is running is skipped, not queued.

        Raises ``InvalidModelDirName`` for an unsafe name, ``JobNotFound`` for
        a name that is unknown or not a complete archive, and
        ``CheckAlreadyRunning`` while a check is still running.
        """
        async with self._lock:
            if self._check_task is not None and not self._check_task.done():
                raise CheckAlreadyRunning("an update check is already running")
            targets = self._check_targets(dir_names)
            self._check_done = 0
            self._check_failures = 0
            self._check_total = len(targets)
            logger.info("update check started: models=%d", self._check_total)
            if not targets:
                return 0
            task = asyncio.create_task(self._run_check(targets), name="update-check")
            self._check_task = task
            task.add_done_callback(self._forget_check)
            return len(targets)

    def check_progress(self) -> CheckProgress:
        """The check the UI polls: running, and how far it has got."""
        task = self._check_task
        return CheckProgress(
            running=task is not None and not task.done(),
            done=self._check_done,
            total=self._check_total,
            failures=self._check_failures,
        )

    async def periodic_check_loop(self, hours: float) -> None:
        """Check every complete archive once, then every *hours* hours (D28).

        One tick that cannot start (a manual check is running, the client is
        unavailable) is skipped, not fatal: the next tick tries again. The
        loop ends only by cancellation, which shutdown does.
        """
        interval = hours * 3600.0
        while True:
            try:
                await self.check_updates(None)
            except JobError as exc:
                logger.warning("the periodic update check could not start: %s", exc)
            await self._sleeper(interval)

    def _check_targets(self, dir_names: list[str] | None) -> list[tuple[str, Manifest]]:
        """The complete archives to check, in name order, running ones skipped."""
        if dir_names is None:
            result = scan_library(self.settings.models_root, self.settings.config_dir)
            targets: list[tuple[str, Manifest]] = []
            for summary in result.models:
                if summary.state != "complete" or summary.repo_id is None:
                    continue
                if self.running_for_dir(summary.dir_name):
                    continue
                manifest = read_manifest(self.settings.models_root / summary.dir_name)
                if manifest is None:
                    continue  # archived between the scan and this read
                targets.append((summary.dir_name, manifest))
            return targets
        targets = []
        seen: set[str] = set()
        for name in dir_names:
            safe = validate_model_dir_name(name)
            if safe in seen:
                continue
            seen.add(safe)
            if self.running_for_dir(safe):
                continue
            model_dir = self.settings.models_root / safe
            if model_dir.is_symlink() or not model_dir.is_dir():
                raise JobNotFound(
                    f"{safe} is not a complete archive; only a complete model can be checked"
                )
            manifest = read_manifest(model_dir)
            if manifest is None:
                raise JobNotFound(
                    f"{safe} is not a complete archive; only a complete model can be checked"
                )
            targets.append((safe, manifest))
        return targets

    async def _run_check(self, targets: list[tuple[str, Manifest]]) -> None:
        """One queued check: one Hub call per model, half a second apart.

        Every outcome is a record (D28): the comparison on success, and the
        failure itself otherwise, with the previous answer's facts kept. A
        job that started meanwhile skips its model without a record, and an
        exception the contract does not know is a logged failure that leaves
        the previous record untouched.
        """
        client = self._get_client()
        started = time.monotonic()
        try:
            for index, (dir_name, manifest) in enumerate(targets):
                if self.running_for_dir(dir_name):
                    logger.warning("skipping the update check of %s: a job is running", dir_name)
                    self._check_done += 1
                    continue
                previous = read_update(self.settings.config_dir, dir_name)
                try:
                    upstream = await asyncio.to_thread(
                        client.upstream_of, manifest.repo_id, manifest.requested_revision
                    )
                except RepositoryGone:
                    self._check_failures += 1
                    logger.warning("update check failed: model=%s, reason=gone", dir_name)
                    record = _kept_failure(manifest, previous, "gone", "repository_gone")
                except RateLimited:
                    self._check_failures += 1
                    logger.warning("update check failed: model=%s, reason=rate_limited", dir_name)
                    record = _kept_failure(manifest, previous, "rate_limited", "rate_limited")
                except HubUnreachable:
                    self._check_failures += 1
                    logger.warning("update check failed: model=%s, reason=unreachable", dir_name)
                    record = _kept_failure(manifest, previous, "unreachable", "hub_unreachable")
                except Exception as exc:  # a bug, not a Hub answer: keep the old record
                    self._check_failures += 1
                    logger.warning("the update check of %s failed: %s", dir_name, exc)
                    self._check_done += 1
                    continue
                else:
                    status: UpdateStatus = (
                        "current" if upstream.revision == manifest.revision else "update_available"
                    )
                    if status == "current":
                        logger.info(
                            "update check current: model=%s, revision=%s",
                            dir_name,
                            _short_revision(manifest.revision),
                        )
                    else:
                        logger.info(
                            "update check available: model=%s, old revision=%s, new revision=%s",
                            dir_name,
                            _short_revision(manifest.revision),
                            _short_revision(upstream.revision),
                        )
                    record = UpdateRecord(
                        status=status,
                        checked_at=now_utc_z(),
                        requested_revision=manifest.requested_revision,
                        upstream_revision=upstream.revision,
                        downloads=upstream.downloads,
                        likes=upstream.likes,
                        created_at=upstream.created_at,
                        last_modified=upstream.last_modified,
                        error=None,
                    )
                write_update(self.settings.config_dir, dir_name, record)
                self._check_done += 1
                if index + 1 < len(targets):
                    await self._sleeper(CHECK_PAUSE_SECONDS)
        finally:
            current = asyncio.current_task()
            if current is None or not current.cancelled():
                logger.info(
                    "update check complete: checked=%d, failures=%d, duration=%.3fs",
                    self._check_done,
                    self._check_failures,
                    time.monotonic() - started,
                )

    def _forget_check(self, task: asyncio.Task[None]) -> None:
        """Drop the bookkeeping of a finished check and retrieve its exception."""
        if self._check_task is task:
            self._check_task = None
        if not task.cancelled():
            task.exception()  # retrieved, so an unexpected death is not silently swallowed

    # -------------------------------------------------------------- startup end

    async def resume_all(self) -> int:
        """Re-enqueue every job the last process left ``in_progress``.

        Finished files are neither downloaded nor hashed again: the spawned task
        re-checks each one against the hash cache (the M1 done-when for
        ``kill -9``). A stale state whose model already has a manifest lost the
        race between step 9's manifest write and the state removal; the
        manifest won, so the state file goes. An Update job is the exception:
        its directory is *supposed* to have the old manifest, so it resumes.
        Outside the download hours nothing begins: the job is written down as
        ``scheduled`` or ``suspended`` and the clock loop starts it when the
        window opens (D31).
        """
        async with self._lock:
            resumed = 0
            try:
                candidates = sorted(jobs_dir(self.settings.config_dir).iterdir())
            except OSError:
                return 0
            opened = self._window_open()
            for candidate in candidates:
                if candidate.name.startswith(".") or candidate.suffix != JOB_STATE_SUFFIX:
                    continue
                state = read_job_state(candidate)
                if state is None or state.status != "in_progress":
                    continue
                if self.is_running(state.repo_id):
                    continue
                if not self._resumable(state, candidate):
                    continue
                if not opened:
                    # Outside the download hours nothing begins (D31): the job
                    # waits, and has arrived nothing or something.
                    state.override_schedule = False
                    state.status = "suspended" if _files_arrived(state) > 0 else "scheduled"
                    state.error = "waiting for the download hours to open"
                    self._persist(state)
                    logger.info(
                        "%s job %s at start: repository=%s, the download hours are closed",
                        _job_kind(state),
                        state.status,
                        state.repo_id,
                    )
                    continue
                logger.info(
                    "resumed job: repository=%s, revision=%s, files done=%d, files total=%d",
                    state.repo_id,
                    _short_revision(state.revision),
                    _files_done(state),
                    len(state.selected_files),
                )
                ensure_incomplete_copy(self.settings.config_dir, model_dir_name(state.repo_id))
                self._spawn(state.repo_id, state)
                resumed += 1
            return resumed

    def _resumable(self, state: JobState, candidate: Path) -> bool:
        """May this job state be acted on? False leaves the file as it is.

        A stale state whose model already has a manifest lost the race between
        step 9's manifest write and the state removal; the manifest won, so
        the state file goes. An Update job is the exception: its directory is
        *supposed* to have the old manifest, so it is kept.
        """
        try:
            model_dir = (self.settings.models_root / model_dir_name(state.repo_id)).resolve()
            model_dir.relative_to(self.settings.models_root.resolve())
        except (InvalidRepoId, ValueError, OSError):
            return False  # not a state this app can act on; leave it for the owner
        if read_manifest(model_dir) is not None and not state.is_update:
            candidate.unlink(missing_ok=True)
            return False
        try:
            model_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return False
        return True

    async def _resume_waiting(self, statuses: tuple[str, ...]) -> int:
        """Start every job whose status is among *statuses*; the window is open.

        Shares the lock with the caller. A job that cannot be acted on is left
        as it is, for the next tick or the owner.
        """
        resumed = 0
        try:
            candidates = sorted(jobs_dir(self.settings.config_dir).iterdir())
        except OSError:
            return 0
        for candidate in candidates:
            if candidate.name.startswith(".") or candidate.suffix != JOB_STATE_SUFFIX:
                continue
            state = read_job_state(candidate)
            if state is None or state.status not in statuses:
                continue
            if self.is_running(state.repo_id):
                continue
            if not self._resumable(state, candidate):
                continue
            state.status = "in_progress"
            state.error = None
            self._persist(state)
            logger.info(
                "resumed job: repository=%s, revision=%s, files done=%d, files total=%d; "
                "the download hours are open",
                state.repo_id,
                _short_revision(state.revision),
                _files_done(state),
                len(state.selected_files),
            )
            ensure_incomplete_copy(self.settings.config_dir, model_dir_name(state.repo_id))
            self._spawn(state.repo_id, state)
            resumed += 1
        return resumed

    async def shutdown(self) -> None:
        """Stop every task cleanly: ask first (the cancel flag), then cancel.

        A running update check has no cancel flag and nothing to persist
        halfway, so it is cancelled at once; a record is only ever written
        whole, after one call has fully answered.
        """
        async with self._lock:
            tasks = [task for task in self._tasks.values() if not task.done()]
            for repo_id in list(self._tasks):
                self._cancel_requested.add(repo_id)
            if tasks:
                self._abort_downloads()
            check = self._check_task
            if check is not None and not check.done():
                check.cancel()
        if tasks:
            _, pending = await asyncio.wait(set(tasks), timeout=SHUTDOWN_GRACE_SECONDS)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
        if check is not None and not check.done():
            check.cancel()
            await asyncio.gather(check, return_exceptions=True)

    # ----------------------------------------------------------------- internals

    def _get_client(self) -> HubClient:
        """The Hub client, built once, on first use."""
        if self._client is None:
            self._client = self._client_factory()
        return self._client

    async def _checked_description(
        self, repo_id: str, revision: str
    ) -> tuple[RepositoryDescription, bool, str | None]:
        """Steps 2 and 3 plus the collision check.

        Returns ``(description, already_archived, archived_revision)``; the
        revision is the one the complete archive is pinned at, or None.
        """
        validate_repo_id(repo_id)  # InvalidRepoId reaches the API layer
        description = await asyncio.to_thread(self._get_client().describe, repo_id, revision)
        for file in description.files:
            if file.path == MANIFEST_NAME:
                raise ManifestNameConflict(
                    f"{repo_id} contains a file named {MANIFEST_NAME}; archiving it would "
                    "collide with this app's own manifest, so it is refused"
                )
        model_dir = self.settings.models_root / model_dir_name(repo_id)
        if model_dir.is_symlink():
            raise JobError(
                f"the archive root already contains a symlink named {model_dir.name}; "
                "symlinks are never followed or overwritten (rule 1)"
            )
        already_archived = False
        archived_revision: str | None = None
        if model_dir.exists():
            manifest = read_manifest(model_dir)
            if manifest is not None:
                if manifest.repo_id != repo_id:
                    raise DirectoryCollision(
                        f"the directory {model_dir.name} already archives {manifest.repo_id}; "
                        f"{repo_id} cannot use the same name"
                    )
                already_archived = True
                archived_revision = manifest.revision
        return description, already_archived, archived_revision

    def _refuse_when_busy(self, repo_id: str) -> None:
        """Refuse a start that would cross another job's repository or name.

        Only ``start`` and ``start_update`` call this, inside the manager lock,
        so two starts cannot race past these checks; ``prepare`` is advisory
        and never reaches them.
        """
        if self.is_running(repo_id):
            raise JobAlreadyRunning(f"a job for {repo_id} is already running")
        dir_name = model_dir_name(repo_id)
        for other in self._tasks:
            if other != repo_id and self.is_running(other) and model_dir_name(other) == dir_name:
                raise DirectoryCollision(
                    f"a job for {other} is running on the directory name {dir_name}, "
                    f"which {repo_id} would share"
                )
        state = read_job_state(state_path(self.settings.config_dir, repo_id))
        if state is None:
            return
        if state.repo_id != repo_id:
            # The state file is named after the directory (jobs/state.py) and
            # the directory name does not identify the repository
            # (archive/paths.py: a/b--c and a--b/c both map to a--b--c), so a
            # state found through this name may belong to another repository.
            # Whatever its status, touching it (resuming, carrying hashes,
            # overwriting) would mix the two repositories' jobs.
            raise DirectoryCollision(
                f"the job state file {dir_name}{JOB_STATE_SUFFIX} belongs to "
                f"{state.repo_id}, which shares the directory name {dir_name} "
                f"with {repo_id}"
            )
        if state.status == "in_progress":
            # Nobody live is working on it, but the state says a job was started
            # and never concluded: resume or cancel it first.
            raise JobAlreadyRunning(
                f"an unfinished job state for {repo_id} is still marked in_progress; "
                "cancel it or delete the model first"
            )

    def _carry_over_resume(self, state: JobState) -> None:
        """Keep the finished files of a failed or paused job of the same revision.

        Every carried hash entry is re-validated against the disk (size and
        mtime) before the new job trusts it, so a stale entry is only ever
        re-downloaded, never trusted.
        """
        old = read_job_state(state_path(self.settings.config_dir, state.repo_id))
        if old is None or old.repo_id != state.repo_id or old.revision != state.revision:
            # The state file is reached through the directory name, which does
            # not identify the repository: hashes never cross repositories.
            return
        if old.status not in ("failed", "paused", *WAITING_STATUSES):
            return
        done = {entry.path for entry in old.selected_files if entry.status == "done"}
        for entry in state.selected_files:
            if entry.path in done:
                entry.status = "done"
        state.hashes = dict(old.hashes)

    def _check_space(self, state: JobState) -> None:
        """Step 5: needed bytes plus a margin against free space, before anything exists."""
        needed = sum(entry.expected_size for entry in state.selected_files)
        margin = SPACE_MARGIN_BYTES + round(SPACE_MARGIN_RATIO * needed)
        try:
            free = self._disk_usage(self.settings.models_root).free
        except OSError as exc:
            raise JobError(f"free space on the archive root cannot be read: {exc}") from exc
        if needed + margin > free:
            raise NotEnoughSpace(
                f"not enough space on {self.settings.models_root}: the selection needs "
                f"{needed} bytes plus a {margin}-byte margin, and only {free} are free"
            )

    def _launch(self, repo_id: str, state: JobState) -> None:
        """Start a prepared job now, or leave it ``scheduled`` (D31).

        Inside the download hours, or when the owner asked for "Start now",
        the task starts at once. Outside them the job is only written down:
        nothing of it is fetched until the window opens, when the clock loop
        starts it by itself. The owner is told when by the job's view.
        """
        if state.override_schedule or self._window_open():
            self._spawn(repo_id, state)
            return
        state.status = "scheduled"
        state.error = "waiting for the download hours to open"
        self._persist(state)
        logger.info(
            "%s job scheduled: repository=%s, revision=%s, files=%d, bytes=%d; the download "
            "hours are closed",
            _job_kind(state),
            repo_id,
            _short_revision(state.revision),
            len(state.selected_files),
            _selected_bytes(state),
        )

    async def start_now(self, repo_id: str) -> JobState:
        """Run a ``scheduled`` job at once, whatever the download hours say (D31)."""
        async with self._lock:
            state = read_job_state(state_path(self.settings.config_dir, repo_id))
            if state is None or self.is_running(repo_id):
                raise JobNotFound(f"no scheduled job exists for {repo_id}")
            if state.status != "scheduled":
                raise JobError(
                    f"the job for {repo_id} is {state.status}, not scheduled; "
                    "only a scheduled job can be started now"
                )
            state.override_schedule = True
            state.status = "in_progress"
            state.error = None
            self._persist(state)
            (self.settings.models_root / model_dir_name(repo_id)).mkdir(parents=True, exist_ok=True)
            ensure_incomplete_copy(self.settings.config_dir, model_dir_name(repo_id))
            self._spawn(repo_id, state)
            return state

    # ------------------------------------------------------- the download hours

    def _window_open(self) -> bool:
        """Is the clock inside the download hours? Without a schedule, always."""
        hours = read_download_hours(self.settings.config_dir) or DownloadHours()
        return hours.is_open(self._clock(), self._zone)

    def download_hours_view(self) -> dict[str, object]:
        """The saved hours as the API shows them (D30), read at this moment.

        A file that exists but cannot be read is no schedule, and is said so
        here, once per call: the clock reads the same file every minute and
        must not repeat the warning.
        """
        config_dir = self.settings.config_dir
        zone, zone_name, known = local_zone()
        now = self._clock()
        hours = read_download_hours(config_dir)
        if hours is None:
            if download_hours_path(config_dir).exists():
                logger.warning(
                    "the download hours under %s cannot be read; every hour is allowed until "
                    "they are saved again",
                    config_dir,
                )
            hours = DownloadHours()
        opened = hours.is_open(now, zone)
        offset = now.astimezone(zone).utcoffset()
        change = hours.next_change(now, zone)
        return {
            "start": hours.start_text if hours.enabled else "00:00",
            "end": hours.end_text if hours.enabled else "00:00",
            "enabled": hours.enabled,
            "open": opened,
            "zone": {
                "name": zone_name,
                "known": known,
                "now": now.isoformat(),
                "utc_offset_minutes": 0 if offset is None else round(offset.total_seconds() / 60),
            },
            "next_change": change.isoformat() if change is not None else None,
        }

    async def apply_schedule(self) -> int:
        """Bring the jobs in line with the download hours; return how many began.

        Outside the window every running job that is not started with "Start
        now" is suspended. Inside it, every job that waits (``scheduled`` or
        ``suspended``) begins. Called at every tick of ``schedule_loop``, and
        by the route that saves the hours, so a change is honoured at once.
        """
        hours = read_download_hours(self.settings.config_dir) or DownloadHours()
        opened = hours.is_open(self._clock(), self._zone)
        async with self._lock:
            if not opened:
                stopped = False
                for repo_id in list(self._tasks):
                    if not self.is_running(repo_id):
                        continue
                    state = read_job_state(state_path(self.settings.config_dir, repo_id))
                    if state is not None and state.override_schedule:
                        continue
                    self._stop_as[repo_id] = "suspended"
                    self._cancel_requested.add(repo_id)
                    stopped = True
                if stopped:
                    self._abort_downloads()
                return 0
            return await self._resume_waiting(WAITING_STATUSES)

    async def schedule_loop(self) -> None:
        """Keep the jobs in line with the clock until shutdown cancels this.

        One tick that cannot start is skipped, not fatal. The wait ends at the
        window's next edge, and otherwise lasts at most a minute, so a change
        of the saved hours or of the system clock is seen without long delay.
        """
        while True:
            try:
                await self.apply_schedule()
            except Exception:
                logger.warning("the download-hours tick failed", exc_info=True)
            hours = read_download_hours(self.settings.config_dir) or DownloadHours()
            try:
                edge = hours.next_change(self._clock(), self._zone)
            except Exception:
                edge = None
            pause = SCHEDULE_TICK_SECONDS
            if edge is not None:
                seconds = (edge - self._clock()).total_seconds()
                pause = min(pause, max(SCHEDULE_MIN_SLEEP_SECONDS, seconds))
            await asyncio.sleep(pause)

    def _spawn(self, repo_id: str, state: JobState) -> None:
        """Register and start the task of one prepared job."""
        self._cancel_requested.discard(repo_id)
        kind = _job_kind(state)
        logger.info(
            "%s job started: repository=%s, revision=%s, files=%d, bytes=%d",
            kind,
            repo_id,
            _short_revision(state.revision),
            len(state.selected_files),
            _selected_bytes(state),
        )
        progress = JobProgress(
            files_done=sum(1 for entry in state.selected_files if entry.status == "done"),
            files_total=len(state.selected_files),
        )
        self._progress[repo_id] = progress
        model_dir = self.settings.models_root / model_dir_name(repo_id)
        task = asyncio.create_task(
            self._run(repo_id, state, model_dir, progress), name=f"archive-{repo_id}"
        )
        self._tasks[repo_id] = task
        task.add_done_callback(functools.partial(self._forget, repo_id))

    def _forget(self, repo_id: str, task: asyncio.Task[None]) -> None:
        """Drop the bookkeeping of a finished task and retrieve its exception."""
        if self._tasks.get(repo_id) is task:
            self._tasks.pop(repo_id, None)
            self._progress.pop(repo_id, None)
            self._cancel_requested.discard(repo_id)
            self._stop_as.pop(repo_id, None)
            self._completing.discard(repo_id)
        if not task.cancelled():
            task.exception()  # retrieved, so an unexpected death is not silently swallowed

    def _persist(self, state: JobState) -> None:
        """Write the job state at a status transition (see the module docstring)."""
        state.updated_at = now_utc_iso()
        write_job_state(self.settings.config_dir, state)

    async def _run(
        self, repo_id: str, state: JobState, model_dir: Path, progress: JobProgress
    ) -> None:
        """Steps 6 to 9 for one job. Never raises: every ending is a persisted state."""
        started = time.monotonic()
        kind = _job_kind(state)
        try:
            await self._archive(repo_id, state, model_dir, progress)
            logger.info(
                "%s job complete: repository=%s, revision=%s, files=%d, bytes=%d, "
                "duration=%.3fs, manifest=%s",
                kind,
                repo_id,
                _short_revision(state.revision),
                len(state.selected_files),
                _selected_bytes(state),
                time.monotonic() - started,
                MANIFEST_NAME,
            )
        except JobCancelled:
            if self._stop_as.get(repo_id) == "suspended":
                self._stop_as.pop(repo_id, None)
                state.status = "suspended"
                state.error = "suspended at the end of the download hours"
                self._persist(state)
                logger.warning(
                    "%s job suspended: the download hours ended, repository=%s, revision=%s, "
                    "files done=%d, files total=%d",
                    kind,
                    repo_id,
                    _short_revision(state.revision),
                    _files_done(state),
                    len(state.selected_files),
                )
            else:
                self._stop_as.pop(repo_id, None)
                state.status = "paused"
                state.error = "paused by the owner"
                self._persist(state)
                logger.warning(
                    "%s job cancelled: repository=%s, revision=%s, files done=%d, files total=%d",
                    kind,
                    repo_id,
                    _short_revision(state.revision),
                    _files_done(state),
                    len(state.selected_files),
                )
        except asyncio.CancelledError:
            # Shutdown ran out of grace and cancelled the task outright.
            if repo_id in self._completing:
                # The model is archived and its state file is gone: no job is
                # left to write down.
                raise
            state.status = "paused"
            state.error = "stopped at shutdown"
            self._persist(state)
            logger.warning(
                "%s job stopped at shutdown: repository=%s, revision=%s, files done=%d, "
                "files total=%d",
                kind,
                repo_id,
                _short_revision(state.revision),
                _files_done(state),
                len(state.selected_files),
            )
        except Exception as exc:  # a job failure is data, not a crash
            state.status = "failed"
            # The one point where error text is persisted: the state file on
            # disk and every API view read from it, so a token shape the Hub
            # echoed in a message stops here (rule 5). Logs are not redacted
            # here; the logging setup already does that.
            state.error = redact_tokens(str(exc))
            if state.is_update:
                # The old manifest is still there and still pins the old
                # revision, while some files on disk may already be the new
                # one's bytes (M2 Update).
                old = read_manifest(model_dir)
                old_revision = old.revision if old is not None else "unknown"
                state.error = (
                    f"{state.error}; the archive still reports its old revision "
                    f"{old_revision} and may no longer match its manifest"
                )
            self._persist(state)
            logger.warning(
                "%s job failed: repository=%s, revision=%s, files done=%d, files total=%d, "
                "reason=%s",
                kind,
                repo_id,
                _short_revision(state.revision),
                _files_done(state),
                len(state.selected_files),
                state.error,
            )
            if not isinstance(exc, (JobError, HubError)):
                logger.exception(
                    "unexpected exception while running the %s job: repository=%s",
                    kind,
                    repo_id,
                )

    async def _archive(
        self, repo_id: str, state: JobState, model_dir: Path, progress: JobProgress
    ) -> None:
        client = self._get_client()
        to_download: list[SelectedFile] = []
        for entry in state.selected_files:
            if repo_id in self._cancel_requested:
                raise JobCancelled(repo_id)
            if entry.status == "done" and self._hash_still_valid(entry, state, model_dir):
                continue  # finished before the restart: not downloaded, not hashed again
            if entry.status in ("done", "downloaded"):
                # Downloaded before the interruption (or the hash cache went
                # stale, say by a touch): the gate decides whether the bytes
                # on disk already pass, before anything is fetched again.
                if await self._gate_and_record(entry, state, model_dir) is None:
                    continue
                entry.status = "pending"  # the leftover did not survive the gate
            to_download.append(entry)
        await self._download_all(repo_id, state, to_download, model_dir, progress, client)
        self._final_gate(state, model_dir)
        self._write_manifest(state, model_dir)
        # The archive root is awake right now: keep the scan's copy of this
        # model up to date (D29), so an open row never waits for the disk.
        # The job ends before the library hears it was completed (D29): the
        # state file goes first, so nothing can see a complete model whose
        # job still exists. A stop between the two leaves a stale copy that
        # the scan at the next start corrects.
        self._completing.add(repo_id)
        remove_job_state(self.settings.config_dir, repo_id)
        await asyncio.to_thread(
            refresh_detail_cache,
            self.settings.config_dir,
            model_dir.relative_to(self.settings.models_root).as_posix(),
            model_dir,
        )
        progress.files_done = progress.files_total

    async def _download_all(
        self,
        repo_id: str,
        state: JobState,
        entries: list[SelectedFile],
        model_dir: Path,
        progress: JobProgress,
        client: HubClient,
    ) -> None:
        """Steps 6 to 8 for the files still to fetch, ``download_workers`` at a time.

        Every file keeps its own client call (D5); only the waiting between
        them is shared. When a file fails, no new file starts and the files in
        flight finish, as the Hub's own ``hf download`` does, so a resume keeps
        them; the job then fails with the first error. A cancel or a shutdown
        stops every file at its next chunk, as before (``_progress_hook``).
        """
        if not entries:
            return
        order = iter(entries)
        failed = False

        async def fetch(entry: SelectedFile) -> None:
            await self._download_with_retry(repo_id, state, entry, model_dir, progress, client)
            reason = await self._gate_and_record(entry, state, model_dir)
            if reason is not None:
                raise JobError(f"the completion gate failed for {entry.path!r}: {reason}")
            progress.files_done = sum(1 for other in state.selected_files if other.status == "done")

        async def lane() -> None:
            nonlocal failed
            for entry in order:
                if failed:
                    return
                if repo_id in self._cancel_requested:
                    # A pause also lands here, between two files: the progress
                    # hook is not heard on every path (see `_abort_downloads`).
                    raise JobCancelled(repo_id)
                try:
                    await fetch(entry)
                except BaseException:
                    failed = True
                    raise

        lanes = [
            asyncio.create_task(lane())
            for _ in range(min(self.settings.download_workers, len(entries)))
        ]
        try:
            outcomes = await asyncio.gather(*lanes, return_exceptions=True)
        except asyncio.CancelledError:
            # Shutdown ran out of grace: the lanes go with this task.
            for lane_task in lanes:
                lane_task.cancel()
            raise
        failure = next(
            (
                outcome
                for outcome in outcomes
                if isinstance(outcome, BaseException)
                and not isinstance(outcome, asyncio.CancelledError)
            ),
            None,
        )
        if failure is not None:
            raise failure

    def _hash_still_valid(self, entry: SelectedFile, state: JobState, model_dir: Path) -> bool:
        """Does the cached hash still describe the file on disk (step 7)?"""
        cache = state.hashes.get(entry.path)
        if cache is None:
            return False
        path = model_dir / entry.path
        try:
            info = path.lstat()
        except OSError:
            return False
        if entry.expected_size != cache.size or info.st_size != cache.size:
            return False
        return info.st_mtime_ns == cache.mtime_ns

    async def _download_with_retry(
        self,
        repo_id: str,
        state: JobState,
        entry: SelectedFile,
        model_dir: Path,
        progress: JobProgress,
        client: HubClient,
    ) -> None:
        """Step 6: one client call, retried only while the error is retryable."""
        attempts = 0
        try:
            while True:
                attempts += 1
                progress.started(entry.path, entry.expected_size)
                hook = self._progress_hook(repo_id, entry, progress)
                aborts_seen = self._abort_generation
                try:
                    await asyncio.to_thread(
                        client.download, repo_id, state.revision, entry.path, model_dir, hook
                    )
                except HubError as exc:
                    if not exc.retryable or attempts >= MAX_ATTEMPTS:
                        detail = (
                            f"status {exc.status_code}"
                            if exc.status_code is not None
                            else "network"
                        )
                        raise JobError(
                            f"downloading {entry.path!r} failed after {attempts} attempt(s) "
                            f"({detail}): {exc}"
                        ) from exc
                    await self._sleeper(
                        BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)]
                    )
                except Exception as exc:
                    if repo_id in self._cancel_requested:
                        # The abort of this job's own pause: stopped, not failed.
                        raise JobCancelled(repo_id) from exc
                    if aborts_seen != self._abort_generation:
                        # Another job's pause aborted the shared Xet session.
                        # Nothing is wrong with this file: fetch it again.
                        if attempts >= MAX_ATTEMPTS:
                            raise JobError(
                                f"downloading {entry.path!r} failed after {attempts} attempt(s) "
                                f"(stopped by a pause): {exc}"
                            ) from exc
                        logger.warning(
                            "download stopped by the pause of another job, fetching again: "
                            "repository=%s, path=%s",
                            repo_id,
                            entry.path,
                        )
                        await self._sleeper(
                            BACKOFF_SECONDS[min(attempts - 1, len(BACKOFF_SECONDS) - 1)]
                        )
                        continue
                    raise
                else:
                    entry.status = "downloaded"
                    self._persist(state)
                    return
        finally:
            # Downloaded, failed or stopped: the file is no longer in flight.
            progress.finished(entry.path)

    def _progress_hook(
        self, repo_id: str, entry: SelectedFile, progress: JobProgress
    ) -> ProgressCallback:
        """Bytes in, cancel out: the one hook of step 6 (see hub/contract.py)."""

        def on_progress(delta: int, total: int) -> None:
            if repo_id in self._cancel_requested:
                raise JobCancelled(repo_id)
            progress.advanced(entry.path, delta, total)

        return on_progress

    async def _gate_and_record(
        self, entry: SelectedFile, state: JobState, model_dir: Path
    ) -> str | None:
        """Steps 7 and 8 for one file: gate, hash, record.

        None when the file passed and the hash is recorded; the reason it
        failed otherwise, for the caller to fail the job with (or to retry the
        download, when a leftover from an interrupted run is on trial).
        """
        reason, cache = await asyncio.to_thread(_gate_and_hash, entry, model_dir)
        if reason is not None or cache is None:
            return reason if reason is not None else "it could not be hashed"
        entry.status = "done"
        state.hashes[entry.path] = cache
        logger.info(
            "%s file complete: repository=%s, path=%s, bytes=%d",
            _job_kind(state),
            state.repo_id,
            entry.path,
            entry.expected_size,
        )
        self._persist(state)
        return None

    def _final_gate(self, state: JobState, model_dir: Path) -> None:
        """Step 8: every selected file passes exists, size and has a local hash."""
        for entry in state.selected_files:
            if entry.status != "done":
                raise JobError(f"the completion gate failed for {entry.path!r}: not done")
            cache = state.hashes.get(entry.path)
            if cache is None:
                raise JobError(f"the completion gate failed for {entry.path!r}: no local hash")
            path = model_dir / entry.path
            try:
                info = path.lstat()
            except OSError as exc:
                raise JobError(f"the completion gate failed for {entry.path!r}: {exc}") from exc
            if path.is_symlink():
                raise JobError(f"the completion gate failed for {entry.path!r}: it is a symlink")
            if info.st_size != entry.expected_size:
                raise JobError(
                    f"the completion gate failed for {entry.path!r}: size {info.st_size}, "
                    f"expected {entry.expected_size}"
                )

    def _write_manifest(self, state: JobState, model_dir: Path) -> None:
        """Step 9: the manifest, written last (AGENTS.md, rule 2)."""
        now = now_utc_iso()
        previous = read_manifest(model_dir) if state.is_update else None
        archived_at = previous.archived_at if previous is not None else now
        updated_at = now if state.is_update else None
        manifest = Manifest(
            repo_id=state.repo_id,
            requested_revision=state.requested_revision,
            revision=state.revision,
            archived_at=archived_at,
            updated_at=updated_at,
            upstream_files=[
                UpstreamFile(path=file.path, size=file.size) for file in state.upstream_files
            ],
            files=[
                ArchivedFile(
                    path=entry.path,
                    size=entry.expected_size,
                    sha256=state.hashes[entry.path].sha256,
                )
                for entry in state.selected_files
            ],
            total_size=sum(entry.expected_size for entry in state.selected_files),
            hub=state.hub,
            tool=ToolBlock(version=hugging_raid.__version__, huggingface_hub=_hub_version()),
        )
        write_manifest(model_dir, manifest)


def _gate_and_hash(
    entry: SelectedFile, model_dir: Path
) -> tuple[str | None, HashCacheEntry | None]:
    """Gate one file and hash it: ``(reason, None)`` on failure, ``(None, cache)`` on pass.

    A file passes when it exists, is not a symlink (AGENTS.md, rule 1), and has
    exactly the size the Hub reported; the hash is then computed from the bytes
    on disk (D4) and returned with the size and mtime that make it cacheable.
    """
    path = model_dir / entry.path
    try:
        info = path.lstat()
    except OSError:
        return "it does not exist", None
    if path.is_symlink():
        return "it is a symlink", None
    if info.st_size != entry.expected_size:
        return f"its size is {info.st_size}, expected {entry.expected_size}", None
    digest = _sha256_file(path)
    return None, HashCacheEntry(size=info.st_size, mtime_ns=info.st_mtime_ns, sha256=digest)
