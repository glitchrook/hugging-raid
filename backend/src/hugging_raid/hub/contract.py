"""The seam between the application and the Hub.

Everything the rest of the app knows about the Hub is in this file: the errors
it can report, the data it returns, and the `HubClient` protocol. Nothing here
imports `huggingface_hub` (AGENTS.md, rule 6), so the job worker and the tests
depend on this contract alone and can be tested without the library.

Retry policy lives with the caller (MILESTONES.md, section 5, step 6):
`HubError.retryable` says whether an error is worth another attempt (429, 5xx,
network). 401, 403 and 404 are not retryable, and neither is a bad repository
id.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Literal, Protocol

from pydantic import BaseModel, Field

from hugging_raid.archive.manifest import HubBlock

#: Called as `on_progress(bytes_so_far_delta, total_size)` while a file downloads.
#: The same hook the worker uses for progress is the one it uses to cancel.
ProgressCallback = Callable[[int, int], None]


class HubError(Exception):
    """A failure talking to the Hub, in the application's own vocabulary.

    ``status_code`` is the HTTP status when there was one. ``retryable`` marks
    the errors the job worker retries with backoff: 429, 5xx and network
    failures. Everything else — 401, 403, 404, a bad repository id — fails the
    job at once.
    """

    def __init__(
        self, message: str, *, status_code: int | None = None, retryable: bool = False
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class RepoNotFound(HubError):
    """The Hub has no such repository (404), or the revision does not exist."""


class RepositoryGone(RepoNotFound):
    """The archived repository is gone from the Hub (M5's check).

    The library raises `RepositoryNotFoundError` both for a 404 and for a
    repository that went private while this app still holds its archive: from
    the check's point of view the repository is no longer there to ask.
    """


class AccessDenied(HubError):
    """The repository is private or gated and this token does not open it (401, 403)."""


class RateLimited(HubError):
    """The Hub answered 429. Retryable."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=429, retryable=True)


class HubServerError(HubError):
    """The Hub answered 5xx. Retryable."""

    def __init__(self, message: str, status_code: int) -> None:
        super().__init__(message, status_code=status_code, retryable=True)


class NetworkError(HubError):
    """The Hub could not be reached at all. Retryable."""

    def __init__(self, message: str) -> None:
        super().__init__(message, retryable=True)


class HubUnreachable(NetworkError):
    """The Hub could not be reached, or could not answer, for the update check.

    A connection failure, a timeout, offline mode and a 5xx all mean the same
    thing to the check: there is no answer to record, so the previous result
    stays. Retryable.
    """


class UpstreamFile:
    """One file of a repository at one revision, as the Hub reported it.

    ``sha256`` is the hash the Hub states for a file it stores with Git LFS,
    or ``None`` when it states none (a plain Git blob). It is what the Hub
    says, never a hash this app computed (D4).
    """

    __slots__ = ("path", "sha256", "size")

    def __init__(self, path: str, size: int, sha256: str | None = None) -> None:
        self.path = path
        self.size = size
        self.sha256 = sha256

    def __repr__(self) -> str:
        return f"UpstreamFile(path={self.path!r}, size={self.size}, sha256={self.sha256!r})"

    def __eq__(self, other: object) -> bool:
        return (
            isinstance(other, UpstreamFile)
            and other.path == self.path
            and other.size == self.size
            and other.sha256 == self.sha256
        )


class HubCard(BaseModel):
    """The model-card facts the model page shows (D24)."""

    #: The Hub sends a licence as a string or as a list; either becomes a list.
    license: list[str] = Field(default_factory=list)
    #: Cards call this ``language`` or ``languages``; both feed this one list.
    languages: list[str] = Field(default_factory=list)
    datasets: list[str] = Field(default_factory=list)
    #: Also a string or a list on the Hub, always a list here.
    base_model: list[str] = Field(default_factory=list)


class HubSafetensors(BaseModel):
    """The Hub's safetensors summary, or an empty one when it sent nothing."""

    total: int | None = None
    parameters: dict[str, int] = Field(default_factory=dict)


class HubModelDetails(BaseModel):
    """The descriptive half of one ``model_info`` answer (D24's model page)."""

    author: str | None = None
    #: ISO 8601 with a ``Z``, exactly as the search renders its timestamps.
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


class HubUpstream:
    """What the update check needs from the Hub: the revision, and a few facts.

    One light ``model_info`` answer, with neither ``files_metadata`` nor
    ``expand`` (M5). ``revision`` is the commit the requested revision resolves
    to right now; the four facts are what the record keeps for Detail.
    """

    __slots__ = ("created_at", "downloads", "last_modified", "likes", "revision")

    def __init__(
        self,
        *,
        revision: str,
        downloads: int | None = None,
        likes: int | None = None,
        created_at: str | None = None,
        last_modified: str | None = None,
    ) -> None:
        self.revision = revision
        self.downloads = downloads
        self.likes = likes
        self.created_at = created_at
        self.last_modified = last_modified

    def __repr__(self) -> str:
        return f"HubUpstream(revision={self.revision!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, HubUpstream) and (
            other.revision == self.revision
            and other.downloads == self.downloads
            and other.likes == self.likes
            and other.created_at == self.created_at
            and other.last_modified == self.last_modified
        )


class RepositoryDescription:
    """Everything one call resolves: the pinned revision, files and descriptions.

    `files` is the *expected list* of MILESTONES.md section 5, step 3: every file
    at `sha`, with its size. `hub` is what the manifest's `hub` block will
    record, so the manifest is written without a second call. `details` is the
    descriptive half the model page needs; it is ephemeral and never stored.
    """

    __slots__ = ("details", "files", "hub", "repo_id", "requested_revision", "sha")

    def __init__(
        self,
        *,
        repo_id: str,
        requested_revision: str,
        sha: str,
        files: Sequence[UpstreamFile],
        hub: HubBlock,
        details: HubModelDetails | None = None,
    ) -> None:
        self.repo_id = repo_id
        self.requested_revision = requested_revision
        self.sha = sha
        self.files = list(files)
        self.hub = hub
        self.details = details if details is not None else HubModelDetails()


class HubSearchResult:
    """One model the Hub found for a search, with only what the Add screen needs."""

    __slots__ = (
        "created_at",
        "downloads",
        "gated",
        "last_modified",
        "library_name",
        "likes",
        "parameter_count",
        "pipeline_tag",
        "repo_id",
        "tags",
    )

    def __init__(
        self,
        *,
        repo_id: str,
        pipeline_tag: str | None = None,
        library_name: str | None = None,
        downloads: int | None = None,
        likes: int | None = None,
        gated: Literal["auto", "manual"] | None = None,
        last_modified: str | None = None,
        created_at: str | None = None,
        tags: Sequence[str] | None = None,
        parameter_count: int | None = None,
    ) -> None:
        self.repo_id = repo_id
        self.pipeline_tag = pipeline_tag
        self.library_name = library_name
        self.downloads = downloads
        self.likes = likes
        self.gated = gated
        self.last_modified = last_modified
        self.created_at = created_at
        self.tags = list(tags) if tags is not None else []
        self.parameter_count = parameter_count

    def __repr__(self) -> str:
        return f"HubSearchResult(repo_id={self.repo_id!r})"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, HubSearchResult) and (
            other.repo_id == self.repo_id
            and other.pipeline_tag == self.pipeline_tag
            and other.library_name == self.library_name
            and other.downloads == self.downloads
            and other.likes == self.likes
            and other.gated == self.gated
            and other.last_modified == self.last_modified
            and other.created_at == self.created_at
            and other.tags == self.tags
            and other.parameter_count == self.parameter_count
        )


class HubClient(Protocol):
    """What the application needs from the Hub (MILESTONES.md, section 5)."""

    def describe(self, repo_id: str, revision: str = "main") -> RepositoryDescription:
        """Resolve *revision* to a full commit sha, list every file with its
        size, and capture the metadata and descriptive fields.

        Raises `InvalidRepoId` for input this app cannot use, `RepoNotFound`,
        `AccessDenied`, `RateLimited`, `HubServerError`, `NetworkError`.
        """
        ...

    def search(self, query: str, limit: int) -> Sequence[HubSearchResult]:
        """Search the Hub for *models* matching *query*, at most *limit* of them.

        Models only: no datasets and no spaces. Raises the same `HubError`
        family as `describe` when the Hub cannot be asked.
        """
        ...

    def upstream_of(self, repo_id: str, revision: str) -> HubUpstream:
        """Ask what *revision* resolves to now, without listing any file.

        The lightest call the check needs (M5): one ``model_info`` with neither
        ``files_metadata`` nor ``expand``. Raises `RepositoryGone`, `RateLimited`
        or `HubUnreachable`; every other input problem raises `InvalidRepoId` or
        a plain `HubError`.
        """
        ...

    def download(
        self,
        repo_id: str,
        sha: str,
        filename: str,
        local_dir: Path,
        on_progress: ProgressCallback | None = None,
    ) -> Path:
        """Download one file at the pinned *sha* into *local_dir*, and return its path.

        One `hf_hub_download` call (D5). `on_progress(delta, total)` reports
        bytes as they arrive and, on the plain HTTP path, is also where
        cancellation is noticed. The returned file is the library's own idea
        of done; the completion gate, not this return value, is what proves it
        (AGENTS.md, rule 3).
        """
        ...

    def abort_downloads(self) -> None:
        """Stop the files in flight now, as well as the callback can.

        Measured on 2026-12-09 against the real Hub: on the Xet path an
        exception raised from the progress callback is swallowed, and the file
        downloads to its end. This is the other half of a pause. Best effort:
        it may stop the transfers of other jobs too, which then download again.
        """
        ...
