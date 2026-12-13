"""A scripted ``HubClient``: the Hub as a table, for offline worker and API tests.

The fake answers ``describe`` from a dictionary of file path to bytes, and
``download`` writes those bytes chunk by chunk, reporting progress through the
hook exactly the way the real client is asked to (``hub/contract.py``). The
knobs the tests need:

* ``download_failures`` — a queue per file: the n-th attempt raises the n-th
  error, so retry and backoff can be asserted attempt by attempt;
* ``writers`` — a callable per file that replaces the byte writer, for files
  that must land wrong (too short, or a symlink);
* ``gate`` + ``gate_file`` — a ``threading.Event`` the download waits on
  between the first and second chunk, so a test can cancel or shut down a job
  while a file is genuinely mid-download;
* ``kill_on`` — the file whose download raises ``ProcessKilled``, a
  ``BaseException`` that escapes the worker's handlers the way ``kill -9``
  would: no cleanup, no persisted failure, the state file stays as it was.
* ``upstream`` / ``upstreams`` / ``upstream_failures`` — the update check's
  answer table, and one failure queue per repository, so every check outcome
  can be scripted.
* ``upstream_gate`` — a ``threading.Event`` the check's Hub call waits on, so
  a test can hold a check open while it asserts 409s, progress or shutdown.

No real token is ever involved (rule 5): nothing here reads the environment.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from hugging_raid.archive.manifest import HubBlock
from hugging_raid.hub.contract import (
    HubError,
    HubModelDetails,
    HubSearchResult,
    HubUpstream,
    ProgressCallback,
    RepoNotFound,
    RepositoryDescription,
    RepositoryGone,
    UpstreamFile,
)
from hugging_raid.jobs.worker import JobCancelled

#: Bytes per fake chunk: small, so two chunks is easy to arrange.
CHUNK = 16

_DEFAULT_SHA = "0" * 40


class ProcessKilled(BaseException):
    """The process died on the spot. Bypasses every ``except Exception`` the worker has."""


class FakeHubClient:
    """The Hub as a table: sizes, bytes, failures on the n-th call.

    The update check has its own knobs: ``upstream`` is the answer for the
    fake's own repository, ``upstreams`` answers several repositories by id,
    and ``upstream_failures`` is a queue per repository whose n-th entry
    fails that repository's n-th call.
    """

    def __init__(
        self,
        *,
        repo_id: str = "org/model",
        sha: str = _DEFAULT_SHA,
        files: dict[str, bytes] | None = None,
        hub: HubBlock | None = None,
        details: HubModelDetails | None = None,
        download_failures: dict[str, list[HubError]] | None = None,
        describe_failures: list[HubError] | None = None,
        writers: dict[str, Callable[[Path], None]] | None = None,
        search_results: list[HubSearchResult] | None = None,
        search_error: HubError | None = None,
        upstream: HubUpstream | None = None,
        upstreams: dict[str, HubUpstream] | None = None,
        upstream_failures: dict[str, list[HubError]] | None = None,
        upstream_gate: threading.Event | None = None,
        gate_file: str | None = None,
        gate: threading.Event | None = None,
        chunk_delay: float = 0.0,
        kill_on: str | None = None,
        deaf: set[str] | None = None,
    ) -> None:
        self.deaf = set(deaf or ())
        self.repo_id = repo_id
        self.sha = sha
        self.files = dict(files or {})
        self.hub = hub if hub is not None else HubBlock()
        self.details = details if details is not None else HubModelDetails()
        self._download_failures = {
            name: list(queue) for name, queue in (download_failures or {}).items()
        }
        self._describe_failures = list(describe_failures or [])
        self._writers = dict(writers or {})
        self._search_results = list(search_results or [])
        self._search_error = search_error
        self.upstream = upstream
        self._upstreams = dict(upstreams or {})
        self._upstream_failures = {
            repo_id: list(queue) for repo_id, queue in (upstream_failures or {}).items()
        }
        self.upstream_gate = upstream_gate
        self.gate_file = gate_file
        self.gate = gate
        self.chunk_delay = chunk_delay
        self.kill_on = kill_on
        self.download_log: list[str] = []  # one entry per attempt, in order
        # An abort, as the real client's does: every download that an abort
        # catches stops at its next chunk with the library's own error.
        self.abort_calls = 0
        self._abort_epoch = 0
        self.describe_log: list[tuple[str, str]] = []
        self.search_log: list[tuple[str, int]] = []
        self.upstream_log: list[tuple[str, str]] = []

    def describe(self, repo_id: str, revision: str = "main") -> RepositoryDescription:
        """The whole step-2-and-3 answer from the table."""
        self.describe_log.append((repo_id, revision))
        if self._describe_failures:
            raise self._describe_failures.pop(0)
        if repo_id != self.repo_id:
            raise RepoNotFound(f"no repository named {repo_id!r}")
        return RepositoryDescription(
            repo_id=repo_id,
            requested_revision=revision,
            sha=self.sha,
            files=[UpstreamFile(path=path, size=len(data)) for path, data in self.files.items()],
            hub=self.hub,
            details=self.details,
        )

    def download(
        self,
        repo_id: str,
        sha: str,
        filename: str,
        local_dir: Path,
        on_progress: ProgressCallback | None = None,
    ) -> Path:
        """Write one file from the table, chunk by chunk, honouring the knobs."""
        self.download_log.append(filename)
        queue = self._download_failures.get(filename)
        if queue:
            raise queue.pop(0)
        if filename == self.kill_on:
            raise ProcessKilled(filename)
        path = local_dir / filename
        writer = self._writers.get(filename)
        if writer is not None:
            writer(path)
            return path
        data = self.files[filename]
        epoch = self._abort_epoch
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("wb") as stream:
            for start in range(0, len(data), CHUNK):
                if epoch != self._abort_epoch:
                    raise RuntimeError("Operation cancelled: Task cancelled")
                if on_progress is not None:
                    try:
                        on_progress(min(CHUNK, len(data) - start), len(data))
                    except JobCancelled:
                        # Like the Xet path (measured 2026-12-09): the callback's
                        # exception is swallowed and the file runs to its end.
                        if filename not in self.deaf:
                            raise
                stream.write(data[start : start + CHUNK])
                if self.chunk_delay:
                    time.sleep(self.chunk_delay)
                if filename == self.gate_file and self.gate is not None and start == 0:
                    self.gate.wait(timeout=30)
        return path

    def abort_downloads(self) -> None:
        self.abort_calls += 1
        self._abort_epoch += 1

    def attempts(self, filename: str) -> int:
        """How many times *filename* was fetched, failures included."""
        return self.download_log.count(filename)

    def search(self, query: str, limit: int) -> list[HubSearchResult]:
        """The search answer from the table, cut to *limit*."""
        self.search_log.append((query, limit))
        if self._search_error is not None:
            raise self._search_error
        return self._search_results[:limit]

    def upstream_of(self, repo_id: str, revision: str) -> HubUpstream:
        """The check's answer from the table, in the contract's three errors."""
        self.upstream_log.append((repo_id, revision))
        queue = self._upstream_failures.get(repo_id)
        if queue:
            raise queue.pop(0)
        if self.upstream_gate is not None:
            # The call runs in the worker's to_thread pool, so blocking here
            # keeps the check running without blocking the event loop.
            self.upstream_gate.wait(timeout=30)
        if self._upstreams:
            answer = self._upstreams.get(repo_id)
            if answer is None:
                raise RepositoryGone(f"no repository named {repo_id!r}")
            return answer
        if repo_id != self.repo_id:
            raise RepositoryGone(f"no repository named {repo_id!r}")
        return self.upstream if self.upstream is not None else HubUpstream(revision=self.sha)


class InstantSleeper:
    """An injectable sleep that records the backoffs instead of waiting."""

    def __init__(self) -> None:
        self.slept: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)


#: Every fake disk holds, besides what is free, this much (owner, 2026-12-11).
FAKE_USED = 512 * 1024**2


class FakeDisk:
    """A disk with a fixed amount of free space, and that much more in use."""

    def __init__(self, free: int, used: int = FAKE_USED) -> None:
        self.free = free
        self.total = free + used


def fake_disk_usage(free: int) -> Callable[[Path], FakeDisk]:
    """A ``disk_usage`` probe that always reports *free* bytes."""

    def probe(_: Path) -> FakeDisk:
        return FakeDisk(free)

    return probe
