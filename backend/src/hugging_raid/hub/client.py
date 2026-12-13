"""`RealHubClient`: the only place the application talks to the real Hub.

AGENTS.md, rule 6: ``huggingface_hub`` is imported by this module and by no
other module of the application — and only lazily, inside the default api
factory, so importing ``hugging_raid.hub.client`` has no side effects. The
frozen `hub/contract.py` is the seam; everything this class raises or returns
is from that contract, so the job worker and the tests never see the library's
own vocabulary.

Why one call per thing (MILESTONES.md, D5): ``snapshot_download`` would return
an existing non-empty folder as success when the Hub fails, and reports no
per-file progress. One ``model_info`` call resolves, lists and describes; one
``hf_hub_download`` call per file downloads, with progress through a
``tqdm_class`` whose ``update`` is both the progress hook and the cancel hook.

The token is never handled here (D12): it comes from ``HF_TOKEN`` alone, and
the library resolves the environment itself. The constructor still requires
the ``hf_home`` this app is configured with because the library keeps its Xet
scratch under ``HF_HOME``, and the default factory exports it as ``HF_HOME``
*before* the first import of the library anywhere in the process —
``huggingface_hub.constants`` freezes that value at import time. No ``token``
argument is passed to any call: the library's default already does exactly D12.

Errors are translated onto the contract's family with the retry flags the
worker's backoff needs: 429, 5xx and network failures are retryable; 401, 403
and 404 are not. Exceptions the translation does not recognise — above all a
cancel raised inside the progress callback — are re-raised unchanged.
"""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Callable
from datetime import datetime
from math import isfinite
from pathlib import Path
from typing import Any, Final, Literal, Protocol, cast

from hugging_raid.archive.manifest import HubBlock
from hugging_raid.archive.paths import validate_repo_id
from hugging_raid.hub.contract import (
    AccessDenied,
    HubCard,
    HubError,
    HubModelDetails,
    HubSafetensors,
    HubSearchResult,
    HubServerError,
    HubUnreachable,
    HubUpstream,
    NetworkError,
    ProgressCallback,
    RateLimited,
    RepoNotFound,
    RepositoryDescription,
    RepositoryGone,
    UpstreamFile,
)

logger = logging.getLogger(__name__)

#: A commit sha as the Hub reports it and the manifest pins it (MILESTONES.md §3).
_SHA_PATTERN = re.compile(r"[0-9a-f]{40}")
_SHA256_PATTERN = re.compile(r"[0-9a-f]{64}")

#: The properties the Add screen's search needs from ``list_models`` (2.4.0's
#: ``expand`` list; models only — there is a separate ``list_datasets``).
_SEARCH_EXPAND: Final = [
    "pipeline_tag",
    "library_name",
    "downloads",
    "likes",
    "gated",
    "lastModified",
    "createdAt",
    "tags",
    "safetensors",
]


class _HfApiLike(Protocol):
    """The slice of ``HfApi`` this client calls, for tests to fake.

    Written from the installed 2.4.0 signatures (rule 7): ``model_info`` takes
    ``revision`` and ``files_metadata`` (``expand`` cannot be combined with
    ``files_metadata`` and is not needed — the ``blobs=true`` response already
    carries the descriptive fields, card data, tags and gating, while the
    update check passes neither, the lightest call, and still gets the sha,
    downloads, likes and last modified); ``hf_hub_download`` takes
    ``revision``, ``local_dir`` and ``tqdm_class``; ``list_models`` takes
    ``search``, ``limit`` and ``expand``.
    """

    def model_info(
        self,
        repo_id: str,
        *,
        revision: str | None = ...,
        files_metadata: bool = ...,
        token: bool | str | None = ...,
    ) -> Any: ...

    def hf_hub_download(
        self,
        repo_id: str,
        filename: str,
        *,
        revision: str | None = ...,
        local_dir: str | Path | None = ...,
        tqdm_class: type[Any] | None = ...,
    ) -> str: ...

    def list_models(
        self,
        *,
        search: str | None = ...,
        limit: int | None = ...,
        expand: list[str] | None = ...,
    ) -> Any: ...


#: Builds the api object on first use. Injectable so the tests can script the Hub.
ApiFactory = Callable[[], "_HfApiLike"]

#: Set once when the library turns out to have been imported before us.
_hf_home_warning_emitted = False


def _nothing(delta: int, total: int) -> None:
    """The progress callback used when the caller wants none: swallow bytes."""


class _ProgressBridge:
    """The smallest progress bar the installed library (2.4.0) accepts.

    The library instantiates ``tqdm_class`` itself (``utils/tqdm.py``, for a
    class that is not its own ``tqdm`` subclass: plain ``cls(**kwargs)``) and
    then drives it as a context manager whose ``update(n)`` receives byte
    deltas — negative too, when a retry rewinds a Range request. The Xet path
    probes the *class* for a callable ``update_transfer``: defining one (as a
    no-op) makes it route both its bars through this class's ``update`` alone,
    so bytes are reported exactly once; the postfix/refresh calls that path
    makes are absorbed as no-ops. Nothing is ever printed.
    """

    def __init__(
        self,
        *,
        desc: str = "",
        total: int | None = None,
        initial: int | float = 0,
        **_extra: Any,
    ) -> None:
        self.desc = desc
        self.total = total
        self.n = initial

    def __enter__(self) -> _ProgressBridge:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def update(self, n: int | float | None = 1) -> None:
        """Count *n* bytes. Overridden per download in `_progress_class`."""

    def update_transfer(self, n: int | float | None = 1) -> None:
        """Absorb the Xet transfer stream so bytes are not reported twice."""

    def set_postfix_str(self, s: str = "", refresh: bool = True) -> None:
        """No display, nothing to do."""

    def set_transfer_postfix_str(self, s: str = "", refresh: bool = True) -> None:
        """No display, nothing to do."""

    def refresh(self) -> None:
        """No display, nothing to do."""

    def close(self) -> None:
        """The download owning this bar is done with it."""


def _progress_class(on_progress: ProgressCallback) -> type[_ProgressBridge]:
    """A bar class whose ``update`` forwards byte deltas to *on_progress*.

    An exception raised by the callback propagates out of the library's
    download loop untouched: that is the cancel path.
    """

    class _Bridge(_ProgressBridge):
        def update(self, n: int | float | None = 1) -> None:
            delta = int(n or 0)
            self.n += delta
            on_progress(delta, int(self.total or 0))

    return _Bridge


class RealHubClient:
    """A `hub contract <hugging_raid.hub.contract.HubClient>` backed by the real library."""

    def __init__(
        self,
        hf_home: Path,
        *,
        endpoint: str | None = None,
        api_factory: ApiFactory | None = None,
    ) -> None:
        """*hf_home* becomes ``HF_HOME`` before the library is first imported.

        *api_factory* overrides how the api object is built (the tests' fake
        Hub); the default is the lazy real import. If the library has already
        been imported in this process with a different ``HF_HOME`` baked into
        its constants, that is warned about once: its scratch would live in
        the wrong place, and only importing the library after this client is
        constructed fixes it.
        """
        self._hf_home = hf_home
        self._endpoint = endpoint
        self._factory: ApiFactory = (
            api_factory if api_factory is not None else self._import_library_api
        )
        self._api: _HfApiLike | None = None
        self._warn_if_library_already_imported()

    def describe(self, repo_id: str, revision: str = "main") -> RepositoryDescription:
        """Resolve, list and describe in one ``model_info`` call (section 5, steps 2 and 3).

        Raises `InvalidRepoId` for an id this app cannot use, and the contract's
        `HubError` family for everything the Hub answers wrong.
        """
        validate_repo_id(repo_id)
        if not revision:
            raise HubError(f"a revision is required to describe {repo_id!r}")
        api = self._api_instance()
        try:
            info = api.model_info(repo_id, revision=revision, files_metadata=True)
        except Exception as exc:
            mapped = _translate(exc, repo_id=repo_id, revision=revision)
            if mapped is not None:
                logger.warning(
                    "hub call failed: operation=describe, repository=%s, error=%s: %s",
                    repo_id,
                    type(exc).__name__,
                    exc,
                )
                raise mapped from exc
            raise
        return _description_from(repo_id, revision, info)

    def search(self, query: str, limit: int) -> list[HubSearchResult]:
        """Search the Hub for models matching *query* (``list_models``, 2.4.0).

        One call, with only the properties the Add screen shows. The Hub sorts
        by its own relevance here; this app does not re-rank anything.
        """
        if not query.strip():
            raise HubError("a search query is required")
        if limit < 1:
            raise HubError("a search limit must be at least 1")
        api = self._api_instance()
        try:
            results = api.list_models(search=query, limit=limit, expand=_SEARCH_EXPAND)
        except Exception as exc:
            mapped = _translate(exc, subject=f"the model search for {query!r}")
            if mapped is not None:
                logger.warning(
                    "hub call failed: operation=search, query=%s, error=%s: %s",
                    query,
                    type(exc).__name__,
                    exc,
                )
                raise mapped from exc
            raise
        found: list[HubSearchResult] = []
        for info in results:
            repo_id = getattr(info, "id", None)
            if not isinstance(repo_id, str) or not repo_id:
                raise HubError("the Hub returned a model without an id")
            found.append(
                HubSearchResult(
                    repo_id=repo_id,
                    pipeline_tag=_optional_str(getattr(info, "pipeline_tag", None)),
                    library_name=_optional_str(getattr(info, "library_name", None)),
                    downloads=_optional_int(getattr(info, "downloads", None)),
                    likes=_optional_int(getattr(info, "likes", None)),
                    gated=_optional_gated(getattr(info, "gated", None)),
                    last_modified=_optional_timestamp(getattr(info, "last_modified", None)),
                    created_at=_optional_timestamp(getattr(info, "created_at", None)),
                    tags=_optional_tags(getattr(info, "tags", None)),
                    parameter_count=_parameter_count(info),
                )
            )
        return found

    def upstream_of(self, repo_id: str, revision: str) -> HubUpstream:
        """The lightest ``model_info`` call: the revision now, and a few facts.

        No ``files_metadata`` and no ``expand`` — with neither of them (2.4.0)
        the library sends no query parameter at all, which is the lightest
        call the check can make, and the answer still carries the sha,
        downloads, likes and last modified. Raises `RepositoryGone`,
        `RateLimited` or `HubUnreachable` for every Hub failure the check can
        act on; input problems raise before any call.
        """
        validate_repo_id(repo_id)
        if not revision:
            raise HubError(f"a revision is required to check {repo_id!r}")
        api = self._api_instance()
        try:
            info = api.model_info(repo_id, revision=revision)
        except Exception as exc:
            mapped = _translate_upstream(exc, repo_id=repo_id, revision=revision)
            if mapped is not None:
                raise mapped from exc
            raise
        return _upstream_from(repo_id, revision, info)

    def download(
        self,
        repo_id: str,
        sha: str,
        filename: str,
        local_dir: Path,
        on_progress: ProgressCallback | None = None,
    ) -> Path:
        """One ``hf_hub_download`` call at the pinned *sha* into *local_dir*.

        `on_progress(delta, total)` sees bytes as they arrive; an exception it
        raises aborts the download and is re-raised as-is (the cancel path).
        """
        validate_repo_id(repo_id)
        if not _SHA_PATTERN.fullmatch(sha):
            raise HubError(
                f"refusing to download {filename!r} of {repo_id!r} at {sha!r}: "
                "only a full commit sha may be pinned, never a branch or tag"
            )
        # Always hand the library a bridge: with tqdm_class=None it would print
        # its own bar on the server's stderr.
        bridge = _progress_class(on_progress if on_progress is not None else _nothing)
        api = self._api_instance()
        try:
            returned = api.hf_hub_download(
                repo_id=repo_id,
                filename=filename,
                revision=sha,
                local_dir=local_dir,
                tqdm_class=bridge,
            )
        except Exception as exc:
            mapped = _translate(exc, repo_id=repo_id, revision=sha, filename=filename)
            if mapped is not None:
                raise mapped from exc
            raise
        return Path(returned)

    def abort_downloads(self) -> None:
        """Stop the Xet transfers in flight with the library's own abort.

        An exception from the progress callback stops a plain HTTP download at
        the next chunk, but the Xet path swallows it (measured 2026-12-09: a
        548 MB file ran to its end, the callback having been called twice). The
        library's answer to an interrupt is ``abort_xet_session``, which stopped
        the same file in 0.02 s. It is private in 2.4.0 and shared by the whole
        process, so it stops every Xet transfer, not only this job's.
        """
        try:
            # Imported here, like the library itself does in ``xet_get``: the
            # module is optional and this is the only code that needs it.
            from huggingface_hub.utils import _xet as xet

            xet.abort_xet_session()  # type: ignore[no-untyped-call]
        except Exception:
            # No hf_xet, or the session cannot be aborted: the cancel flag and
            # the hook still end the job at the next file.
            logger.debug("the Xet session could not be aborted", exc_info=True)

    def _api_instance(self) -> _HfApiLike:
        if self._api is None:
            self._api = self._factory()
        return self._api

    def _import_library_api(self) -> _HfApiLike:
        """The default factory: export ``HF_HOME``, then import the library once.

        Must run before anything else imports ``huggingface_hub``: its constants
        module freezes ``HF_HOME`` at import time, and its Xet scratch is kept
        under it (D13).
        """
        os.environ["HF_HOME"] = str(self._hf_home)
        import huggingface_hub

        api: Any = huggingface_hub.HfApi(endpoint=self._endpoint)
        return cast("_HfApiLike", api)

    def _warn_if_library_already_imported(self) -> None:
        """One warning when the library was imported before us, with another HF_HOME."""
        global _hf_home_warning_emitted
        if _hf_home_warning_emitted:
            return
        if "huggingface_hub" not in sys.modules:
            return
        constants = sys.modules.get("huggingface_hub.constants")
        baked = getattr(constants, "HF_HOME", None)
        if baked is not None and Path(baked) != self._hf_home:
            logger.warning(
                "huggingface_hub was imported before RealHubClient was built, with HF_HOME=%s "
                "frozen in its constants; this client is configured for %s, so the library's "
                "scratch lives in the wrong place. Construct the client before anything else "
                "imports the library.",
                baked,
                self._hf_home,
            )
            _hf_home_warning_emitted = True


def _description_from(repo_id: str, revision: str, info: Any) -> RepositoryDescription:
    """Map one `ModelInfo` onto the contract; anything unexpected is a hard error.

    The metadata is typed ``Any`` on purpose (the library's types are not
    imported at module top), so the load-bearing fields — the sha and every
    file size — are validated here instead.
    """
    sha = getattr(info, "sha", None)
    if not isinstance(sha, str) or not _SHA_PATTERN.fullmatch(sha):
        # A branch or tag name in place of a sha must never reach `revision`.
        raise HubError(
            f"the Hub did not resolve revision {revision!r} of {repo_id!r} to a commit sha "
            f"(got {sha!r}); pinning a non-commit revision is not supported"
        )
    siblings = getattr(info, "siblings", None)
    if siblings is None:
        raise HubError(f"the Hub listed no files for {repo_id!r} at revision {revision!r}")
    files: list[UpstreamFile] = []
    for sibling in siblings:
        path = getattr(sibling, "rfilename", None)
        size = getattr(sibling, "size", None)
        if not isinstance(path, str) or not path:
            raise HubError(f"the Hub reported a file without a name for {repo_id!r}")
        if not isinstance(size, int) or isinstance(size, bool):
            raise HubError(
                f"the Hub did not report a size for {path!r} in {repo_id!r} at {revision!r}; "
                "the space check and the completion gate need one"
            )
        # Only a file the Hub stores with Git LFS carries a hash it states;
        # it is display convenience, so an odd value degrades to "none".
        files.append(
            UpstreamFile(
                path=path, size=size, sha256=_optional_sha256(getattr(sibling, "lfs", None))
            )
        )
    card_data = getattr(info, "card_data", None)
    license_ = getattr(card_data, "license", None)
    tags = getattr(info, "tags", None) or []
    # Gating comes as false or as "auto"/"manual": any gating is gated for us.
    hub = HubBlock(
        license=license_ if isinstance(license_, str) else None,
        pipeline_tag=_optional_str(getattr(info, "pipeline_tag", None)),
        library_name=_optional_str(getattr(info, "library_name", None)),
        tags=[str(tag) for tag in tags],
        gated=bool(getattr(info, "gated", False)),
        card=_manifest_card_from(info),
    )
    return RepositoryDescription(
        repo_id=repo_id,
        requested_revision=revision,
        sha=sha,
        files=files,
        hub=hub,
        details=_details_from(info),
    )


def _upstream_from(repo_id: str, revision: str, info: Any) -> HubUpstream:
    """Map one light ``ModelInfo`` onto the check's answer.

    Only the sha is load-bearing — the record compares it with the manifest's
    pinned revision — so an answer without a full commit sha is refused. The
    three facts are optional and degrade to ``None``, exactly like the model
    page's descriptive fields.
    """
    sha = getattr(info, "sha", None)
    if not isinstance(sha, str) or not _SHA_PATTERN.fullmatch(sha):
        # A branch or tag in place of a sha would make the comparison lie.
        raise HubError(
            f"the Hub did not resolve revision {revision!r} of {repo_id!r} to a commit sha "
            f"(got {sha!r}); an update check needs the revision it resolved to"
        )
    return HubUpstream(
        revision=sha,
        downloads=_optional_int(getattr(info, "downloads", None)),
        likes=_optional_int(getattr(info, "likes", None)),
        created_at=_optional_timestamp(getattr(info, "created_at", None)),
        last_modified=_optional_timestamp(getattr(info, "last_modified", None)),
    )


def _details_from(info: Any) -> HubModelDetails:
    """The model page's descriptive fields, all from the same ``ModelInfo``.

    Nothing here is load-bearing for the archive: a missing or wrong-shaped
    value becomes ``None`` or an empty list, because an odd Hub answer must not
    stop the owner from seeing the files and starting a job.
    """
    return HubModelDetails(
        author=_optional_str(getattr(info, "author", None)),
        created_at=_optional_timestamp(getattr(info, "created_at", None)),
        last_modified=_optional_timestamp(getattr(info, "last_modified", None)),
        downloads=_optional_int(getattr(info, "downloads", None)),
        likes=_optional_int(getattr(info, "likes", None)),
        trending_score=_optional_float(getattr(info, "trending_score", None)),
        pipeline_tag=_optional_str(getattr(info, "pipeline_tag", None)),
        library_name=_optional_str(getattr(info, "library_name", None)),
        tags=_optional_tags(getattr(info, "tags", None)),
        card=_card_from(getattr(info, "card_data", None)),
        safetensors=_safetensors_from(getattr(info, "safetensors", None)),
    )


def _card_from(card_data: Any) -> HubCard | None:
    """The card facts, with the Hub's string-or-list shapes normalised.

    Installed 2.4.0 parses ``cardData`` into ``ModelCardData``. Its known field
    is ``language``; a card that says ``languages`` is kept as extra metadata by
    that class, and both are read here. Raw dictionaries are accepted too, so a
    malformed answer still degrades instead of failing.
    """
    if card_data is None:
        return None
    if not isinstance(card_data, dict) and not callable(getattr(card_data, "get", None)):
        return None

    def field(name: str) -> Any:
        if isinstance(card_data, dict):
            return card_data.get(name)
        return card_data.get(name)

    return HubCard(
        license=_optional_strings(field("license")),
        languages=(_optional_strings(field("language")) + _optional_strings(field("languages"))),
        datasets=_optional_strings(field("datasets")),
        base_model=_optional_strings(field("base_model")),
    )


def _safetensors_from(value: Any) -> HubSafetensors | None:
    """The Hub's summary, or ``None`` when it sent nothing usable.

    ``SafeTensorsInfo`` is both an object and a dictionary in 2.4.0; malformed
    entries disappear rather than failing the prepare.
    """
    if value is None:
        return None
    if isinstance(value, dict):
        parameters = value.get("parameters")
        total = value.get("total")
    else:
        parameters = getattr(value, "parameters", None)
        total = getattr(value, "total", None)
    if not isinstance(parameters, dict):
        parameters = {}
    counts = {
        dtype: count
        for dtype, count in parameters.items()
        if isinstance(dtype, str) and isinstance(count, int) and not isinstance(count, bool)
    }
    usable_total = _optional_int(total)
    if usable_total is None and not counts:
        return None
    return HubSafetensors(total=usable_total, parameters=counts)


def _manifest_card_from(info: Any) -> dict[str, Any]:
    """`hub.card`: the safetensors parameter dtypes the classifier reads (§4, row 9).

    The installed 2.4.0 carries them as ``info.safetensors`` (``SafeTensorsInfo``,
    ``hf_api.py``), whose ``parameters`` is a dict keyed by dtype —
    ``{"F32": 127463, "BF16": 2}``. Absent, wrong-shaped, or empty stays ``{}``,
    and only dtype/count pairs survive: the card is a display convenience, and
    odd Hub metadata must never stop a manifest from being written.
    """
    summary = _safetensors_from(getattr(info, "safetensors", None))
    if summary is None or not summary.parameters:
        return {}
    return {"safetensors": {"parameters": summary.parameters}}


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) else None


def _optional_sha256(lfs: Any) -> str | None:
    """The LFS pointer's SHA-256 when it is a well-formed one, else ``None``."""
    value = getattr(lfs, "sha256", None)
    return value if isinstance(value, str) and _SHA256_PATTERN.fullmatch(value) else None


def _optional_int(value: Any) -> int | None:
    """An int as the contract reports it; a bool is not a count."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _optional_float(value: Any) -> float | None:
    """A finite number as the contract reports it; a bool is not a score."""
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return float(value)
    return None


def _optional_gated(value: Any) -> Literal["auto", "manual"] | None:
    """The Hub's gating modes; every other answer means "not shown"."""
    if value == "auto":
        return "auto"
    if value == "manual":
        return "manual"
    return None


def _optional_timestamp(value: Any) -> str | None:
    """A timestamp as the Add screen and model page format it; malformed disappear.

    ``ModelInfo`` parses the Hub's ``createdAt`` and ``lastModified`` into
    timezone-aware ``datetime`` objects. Rendering them back with millisecond
    precision gives the Hub's ISO form again; a fake or future object that
    already carries a string is passed through unchanged.
    """
    if isinstance(value, str) and value != "":
        return value
    if isinstance(value, datetime):
        rendered = value.isoformat(timespec="milliseconds")
        return rendered.replace("+00:00", "Z")
    return None


def _optional_tags(value: Any) -> list[str]:
    """The Hub's tags, with anything that is not a non-empty string dropped."""
    if not isinstance(value, (list, tuple)):
        return []
    return [tag for tag in value if isinstance(tag, str) and tag != ""]


def _optional_strings(value: Any) -> list[str]:
    """The Hub's string-or-list card fields, normalised to non-empty strings."""
    if isinstance(value, str):
        return [value] if value != "" else []
    if not isinstance(value, (list, tuple)):
        return []
    return [item for item in value if isinstance(item, str) and item != ""]


def _parameter_count(info: Any) -> int | None:
    """The safetensors total, when the Hub reported one usable integer."""
    safetensors = getattr(info, "safetensors", None)
    total = getattr(safetensors, "total", None)
    if total is None and isinstance(safetensors, dict):
        total = safetensors.get("total")
    return _optional_int(total)


def _translate_upstream(
    exc: BaseException,
    *,
    repo_id: str,
    revision: str,
) -> HubError | None:
    """Map a failed check call onto the three outcomes a record can keep.

    ``RepositoryNotFoundError`` and ``RevisionNotFoundError`` are matched on
    the library's own classes before the generic translation, because the
    library raises the first for a private repository as well as a deleted
    one: either way the repository is gone from this app's point of view. For
    everything else the generic translation runs and is narrowed: a 404 is
    gone, a 429 is rate limited, a network failure is unreachable, and the
    remaining answers (above all 5xx and access denials) mean "no answer to
    record", so the check keeps the previous result as unreachable. None
    still means "not mine" and the exception reaches the caller unchanged.
    """
    from huggingface_hub.errors import (
        GatedRepoError,
        RepositoryNotFoundError,
        RevisionNotFoundError,
    )

    if isinstance(exc, GatedRepoError):
        # A gated repository exists; this token merely cannot open it. It is
        # not gone, so the check keeps the previous answer instead of saying so.
        return HubUnreachable(f"the Hub refused access to {repo_id!r}: it is gated")
    if isinstance(exc, (RepositoryNotFoundError, RevisionNotFoundError)):
        code = _status_of(exc, 404)
        return RepositoryGone(
            f"the Hub no longer has {repo_id!r} at revision {revision!r} (HTTP {code})",
            status_code=code,
        )
    mapped = _translate(exc, repo_id=repo_id, revision=revision)
    if mapped is None:
        return None
    if isinstance(mapped, RateLimited):
        return mapped
    if isinstance(mapped, RepoNotFound):
        return RepositoryGone(str(mapped), status_code=mapped.status_code)
    if isinstance(mapped, NetworkError):
        return HubUnreachable(str(mapped))
    return HubUnreachable(f"the Hub could not answer for {repo_id!r}: {mapped}")


def _translate(
    exc: BaseException,
    *,
    repo_id: str = "",
    revision: str | None = None,
    filename: str | None = None,
    subject: str | None = None,
) -> HubError | None:
    """Map a library exception onto the contract's family, or return None.

    None means "not mine": the exception must reach the caller unchanged — a
    cancel raised inside the progress callback, or a bug. ``GatedRepoError``
    and ``RepositoryNotFoundError`` are matched before the generic
    ``HfHubHTTPError`` they derive from, and a `LocalEntryNotFoundError` (how
    the library wraps a failed metadata call when no local file exists) is
    translated through its cause so a 429 during the HEAD stays retryable.
    *subject* overrides the default "repository/file" wording, for calls (the
    search) that are not about one repository.
    """
    import httpx2
    from huggingface_hub.errors import (
        GatedRepoError,
        HfHubHTTPError,
        LocalEntryNotFoundError,
        OfflineModeIsEnabled,
        RepositoryNotFoundError,
        RevisionNotFoundError,
    )

    subject = subject or (
        f"file {filename!r} of {repo_id!r}" if filename else f"repository {repo_id!r}"
    )

    if isinstance(exc, OfflineModeIsEnabled):
        return NetworkError(f"cannot reach the Hub for {subject}: offline mode is enabled")

    if isinstance(exc, GatedRepoError):
        code = _status_of(exc, 403)
        return AccessDenied(
            f"access to {repo_id!r} is gated and this token does not open it (HTTP {code}); "
            "request access on the repository page, then try again",
            status_code=code,
        )
    if isinstance(exc, RevisionNotFoundError):
        return RepoNotFound(
            f"the Hub has no revision {revision!r} for {repo_id!r} (HTTP {_status_of(exc, 404)})",
            status_code=_status_of(exc, 404),
        )
    if isinstance(exc, RepositoryNotFoundError):
        code = _status_of(exc, 404)
        if code in (401, 403):
            # The Hub answers 401 for a private repository and for one that
            # does not exist, to avoid telling which; both mean "not yours".
            return AccessDenied(
                f"the Hub refused access to {repo_id!r} (HTTP {code}): the repository is private, "
                "or the token is missing, expired or rejected",
                status_code=code,
            )
        return RepoNotFound(
            f"the Hub has no repository {repo_id!r} at revision {revision!r} (HTTP {code})",
            status_code=code,
        )

    if isinstance(exc, HfHubHTTPError):
        code = _status_of(exc, None)
        if code == 404:
            return RepoNotFound(
                f"the Hub has no {subject} at revision {revision!r} (HTTP 404)",
                status_code=404,
            )
        if code in (401, 403):
            return AccessDenied(
                f"the Hub refused access to {subject} (HTTP {code}): the token is missing, "
                "expired or rejected",
                status_code=code,
            )
        if code == 429:
            return RateLimited(f"the Hub is rate-limiting requests for {subject} (HTTP 429)")
        if code is not None and code >= 500:
            return HubServerError(f"the Hub answered HTTP {code} for {subject}", code)
        return HubError(f"the Hub answered HTTP {code} for {subject}: {exc}", status_code=code)

    if isinstance(exc, LocalEntryNotFoundError):
        cause = exc.__cause__
        if isinstance(cause, Exception):
            from_cause = _translate(cause, repo_id=repo_id, revision=revision, filename=filename)
            if from_cause is not None:
                return from_cause
        return NetworkError(f"could not locate {subject} on the Hub or on disk: {exc}")

    if isinstance(exc, (httpx2.ConnectError, httpx2.TimeoutException, httpx2.RemoteProtocolError)):
        return NetworkError(f"could not reach the Hub for {subject}: {exc}")

    if isinstance(exc, OSError):
        # What is left of OSError here is local and terminal: a downloaded
        # file whose size did not match, a full disk. Never retried blind.
        return HubError(f"downloading {subject} failed locally: {exc}")

    return None


def _status_of(exc: BaseException, default: int | None) -> int | None:
    """The HTTP status the library's error carries, or *default* when there is none."""
    status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else default
