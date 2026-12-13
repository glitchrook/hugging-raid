"""Parse the Add input: a Hub URL, an ``hf://`` URI, or a bare repository id.

MILESTONES.md section 5, step 1. Pure functions, no I/O: whatever the owner
pasted into the Add box becomes a repository id plus an optional revision, or
one error a human can act on. There is exactly one error type — callers have
one thing to catch and the API one shape to show — so no zoo of scheme,
host and path errors.

Accepted spellings (``<revision>`` may itself contain ``/``, as ``refs/pr/6``):

* ``https://huggingface.co/<org>/<name>``, with or without a trailing slash
  or a query string;
* ``.../<org>/<name>/tree/<revision>`` — the revision is extracted;
* the same paths on ``www.huggingface.co`` and ``hf.co``, over ``http`` or
  ``https``;
* ``hf://<org>/<name>`` and ``hf:///<org>/<name>``;
* a bare ``<org>/<name>``.

Everything else — another host, another scheme, a URL that points at one file
or at a page of the site, an id with the wrong shape — is rejected with a
message that says what to paste instead.
"""

from __future__ import annotations

import dataclasses
from urllib.parse import urlsplit

from hugging_raid.archive.paths import InvalidRepoId, validate_repo_id

#: Hosts whose URLs are Hub repository URLs. ``hf.co`` is the Hub's short alias.
_HUB_HOSTS = frozenset({"huggingface.co", "www.huggingface.co", "hf.co"})


class RepoInputError(ValueError):
    """The Add input is not something this app can turn into a repository."""


@dataclasses.dataclass(frozen=True)
class ParsedRepoInput:
    """What the Add input reduced to: a repository id and maybe a revision."""

    repo_id: str
    #: The revision the URL named, verbatim; None means the default (`main`).
    revision: str | None = None


def parse_repo_input(text: str) -> ParsedRepoInput:
    """Turn the pasted *text* into a `ParsedRepoInput`.

    Raises `RepoInputError` — always this one type — with a message that names
    what was wrong and what a valid input looks like.
    """
    raw = text.strip()
    if not raw:
        raise RepoInputError("paste a Hub URL, an hf:// URI, or an org/name repository id")
    if raw.lower().startswith("hf://"):
        return ParsedRepoInput(repo_id=_repo_id(_parts_of_hf_uri(raw)))
    if "://" in raw:
        return _from_url(raw)
    return ParsedRepoInput(repo_id=_repo_id(raw))


def _from_url(raw: str) -> ParsedRepoInput:
    """A Hub page URL: ``/<org>/<name>`` or ``/<org>/<name>/tree/<revision>``."""
    split = urlsplit(raw)
    if split.scheme not in ("http", "https"):
        raise RepoInputError(
            f"{split.scheme!r} is not a way to name a repository; paste the repository page URL "
            "(https://huggingface.co/org/name), an hf:// URI, or an org/name id"
        )
    host = (split.hostname or "").lower()
    if host not in _HUB_HOSTS:
        raise RepoInputError(
            f"{host or '(no host)'!r} is not the Hugging Face Hub; "
            "paste the repository page URL, https://huggingface.co/org/name"
        )
    segments = [segment for segment in split.path.split("/") if segment]
    if len(segments) < 2:
        raise RepoInputError(
            "this URL has no repository in it; a Hub repository URL looks like "
            "https://huggingface.co/org/name"
        )
    repo_id = _repo_id("/".join(segments[:2]))
    if len(segments) == 2:
        return ParsedRepoInput(repo_id=repo_id)
    if segments[2] == "tree":
        revision = _revision_from_tree(segments[3:])
        return ParsedRepoInput(repo_id=repo_id, revision=revision)
    raise RepoInputError(
        f"{'/'.join(segments[2:])!r} after org/name is not something this app can archive from; "
        "paste the repository page URL itself, or one ending in /tree/<revision>"
    )


def _parts_of_hf_uri(raw: str) -> str:
    """The ``org/name`` body of an ``hf://`` URI, or a `RepoInputError`."""
    parts = [part for part in raw[len("hf://") :].split("/") if part]
    if len(parts) != 2:
        raise RepoInputError(
            "an hf:// URI here names a repository, as hf://org/name — not one file or folder "
            f"inside one: {raw!r}"
        )
    return "/".join(parts)


def _revision_from_tree(segments: list[str]) -> str:
    """The revision out of everything after ``/tree/`` (it may contain ``/``)."""
    if not segments:
        raise RepoInputError(
            "this URL ends at /tree/ with no revision after it; "
            "paste .../tree/<revision> or the plain repository page URL"
        )
    if any(segment in (".", "..") for segment in segments):
        raise RepoInputError(
            f"{'/'.join(segments)!r} is not a revision this app can ask the Hub for"
        )
    return "/".join(segments)


def _repo_id(candidate: str) -> str:
    """*candidate* validated as ``org/name``; `InvalidRepoId` becomes our one error."""
    try:
        return validate_repo_id(candidate)
    except InvalidRepoId as exc:
        raise RepoInputError(f"{exc} (from input {candidate!r})") from exc
