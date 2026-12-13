"""Serving the built frontend, with the fallback a single-page app needs.

The build output is a set of real files plus ``index.html``. A path that
names a real file inside the static directory is served as that file,
whatever the client asked for. ``/api/`` is never answered with the
frontend: the API owns that prefix. A missing path under ``assets/`` is
the build's own business, so it gets the JSON 404 envelope, and so does
the bare ``assets/`` directory when it has no ``index.html``. Any other
missing path is a client-side route: ``index.html`` when the request
accepts HTML, the error envelope when it does not.

Paths that must not reach the disk at all — dot-dot segments, absolute
paths, backslashes, NUL bytes — and symlinks that lead outside the static
directory are refused with the envelope, never fallen back.

The registered router must be included **last**, so that API routes are
matched first and the catch-all only sees what nobody claimed.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import NoReturn

from fastapi import APIRouter, Request
from starlette.exceptions import HTTPException
from starlette.responses import FileResponse, Response

INDEX = "index.html"


def frontend_router(static_dir: Path) -> APIRouter:
    """Build the catch-all router that serves *static_dir*."""
    router = APIRouter()

    async def serve_frontend(request: Request, path: str) -> Response:
        return await _serve(static_dir, path, request.headers.get("accept"))

    # HEAD answers like GET without a body: a file server answers HEAD too.
    router.add_api_route(
        "/{path:path}", serve_frontend, methods=["GET", "HEAD"], include_in_schema=False
    )
    return router


def _relative_path(path: str) -> str | None:
    """Reduce a URL path to a safe relative path, or ``None`` if it cannot be one.

    ``..`` segments, absolute paths, backslashes and NUL bytes are refused
    rather than resolved: encoded dot-dot and absolute paths must not reach
    anything outside the static directory. The root URL arrives as an empty
    string and is the static directory itself, so ``index.html`` answers it.
    """
    if "\x00" in path or "\\" in path:
        return None
    if not path:
        return "."
    normalised = os.path.normpath(path)
    if os.path.isabs(normalised) or normalised == ".." or normalised.startswith("../"):
        return None
    return normalised


def _is_under(relative: str, directory: str) -> bool:
    """Does *relative* name *directory* itself or something inside it?"""
    return relative == directory or relative.startswith(directory + "/")


def _accepts_html(accept: str | None) -> bool:
    """Does the request's ``Accept`` header ask for HTML?

    No header at all accepts HTML, like a plain navigation. A header accepts
    HTML when one of its entries is ``text/html`` or ``*/*`` with a quality
    value above 0 (RFC 9110, sections 12.5.1 and 12.5.4: ``q=0`` means
    "not acceptable in any quantity").
    """
    if accept is None:
        return True
    for entry in accept.split(","):
        media_type, _, parameters = entry.partition(";")
        if media_type.strip().lower() in ("text/html", "*/*") and _quality(parameters) > 0:
            return True
    return False


def _quality(parameters: str) -> float:
    """The quality value of one ``Accept`` entry: 1 when it has none."""
    for parameter in parameters.split(";"):
        key, has_value, value = parameter.strip().partition("=")
        if key.lower() == "q" and has_value:
            try:
                return float(value)
            except ValueError:
                return 0.0
    return 1.0


def _not_found() -> NoReturn:
    raise HTTPException(status_code=404)


async def _serve(static_dir: Path, path: str, accept: str | None) -> Response:
    relative = _relative_path(path)
    if relative is None:
        _not_found()
    # The API prefix is never answered with the frontend. Known API routes are
    # matched before this catch-all; an unknown /api/ path lands here and gets
    # the error envelope, like every other API failure.
    if _is_under(relative, "api"):
        _not_found()

    # A path that names a real file is served, whatever the client asked for.
    # A directory counts through its index.html.
    candidate = static_dir / relative
    try:
        if candidate.is_dir():
            candidate = candidate / INDEX
        resolved = candidate.resolve()
        resolved.relative_to(static_dir.resolve())
        if resolved.is_file():
            return _file_response(resolved, hashed=_is_under(relative, "assets"))
    except OSError:
        # The file system cannot answer — a component longer than its name
        # limit, say. That is a missing path, not a server error.
        pass
    except ValueError:
        # Resolving the path left the static directory: a symlink out is
        # refused, never fallen back to index.html.
        _not_found()

    # assets/ holds the build's own hashed files: one that is not there is
    # gone, not a client-side route, and the bare directory has no index.html
    # of its own.
    if _is_under(relative, "assets"):
        _not_found()

    # Any other missing path is a client-side route: the application entry
    # point when the request accepts HTML, the envelope when it does not.
    if _accepts_html(accept):
        entry_point = _served_index(static_dir)
        if entry_point is not None:
            return _file_response(entry_point, hashed=False)

    _not_found()


#: A hashed build file never changes under its name: a year, immutable.
IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
#: Everything else, ``index.html`` first of all, is asked about every time.
REVALIDATE_CACHE = "no-cache"


def _file_response(path: Path, *, hashed: bool) -> FileResponse:
    """A file with the cache policy its name deserves.

    ``index.html`` names the hashed files; cached, it would keep serving an
    old build after an upgrade, with the old files it names (D27). The hashed
    files themselves are safe to keep for as long as the browser likes.
    """
    headers = {"cache-control": IMMUTABLE_CACHE if hashed else REVALIDATE_CACHE}
    return FileResponse(path, headers=headers)


def _served_index(static_dir: Path) -> Path | None:
    """The application entry point, when the build actually has one."""
    contained = _contained_index(static_dir)
    if contained is None:
        return None
    try:
        if contained.is_file():
            return contained
    except OSError:  # pragma: no cover - the index path is a short, plain name
        pass
    return None


def _contained_index(static_dir: Path) -> Path | None:
    """Resolve ``index.html`` and keep it only if it stays inside *static_dir*."""
    try:
        resolved = (static_dir / INDEX).resolve()
        resolved.relative_to(static_dir.resolve())
    except (OSError, ValueError):
        # Unresolvable, or a link that leads out of the static directory.
        return None
    return resolved
