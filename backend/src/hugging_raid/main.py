"""The FastAPI application.

``hugging_raid.main:app`` is what uvicorn serves (``make dev`` and the
container entrypoint both do). ``create_app`` builds it, so tests can build
their own instance with their own settings.

M1 adds the job manager: ``create_app`` puts it (and the settings) on
``app.state``, and the lifespan resumes interrupted jobs at startup and stops
running ones at shutdown. The real Hub client is constructed lazily inside
the manager, so building the app — and importing this module — never touches
the Hub library. Tests inject a fake client, an instant sleeper and a fake
disk probe instead.

M5 adds the periodic upstream check to the same lifespan: when
``update_check_hours`` is above zero, one check of every model runs after the
jobs are resumed, then one every N hours, and shutdown cancels it (D28).
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI
from starlette.datastructures import Headers
from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

import hugging_raid
from hugging_raid.api.routes import router as api_router
from hugging_raid.archive.detail_cache import refresh_all_copies
from hugging_raid.errors import ERROR_RESPONSES, envelope_response, register_error_handlers
from hugging_raid.frontend import frontend_router
from hugging_raid.hub.contract import HubClient
from hugging_raid.jobs.worker import (
    Clock,
    DiskUsageProbe,
    JobManager,
    Sleeper,
    real_client_factory,
)
from hugging_raid.logging_setup import configure_logging
from hugging_raid.settings import Settings

logger = logging.getLogger(__name__)


class HeadIsGetOnApi:
    """Answer HEAD under ``/api/`` exactly like GET (RFC 9110, section 9.3.2).

    HEAD is GET without the message body, so every API route is written once,
    for GET, and this middleware lends it to HEAD: a HEAD request to an API
    path is routed as the GET it is defined as, and the HTTP layer omits the
    body (uvicorn's protocol implementation for real clients, the test client
    for tests). One rule for the whole API, no per-route HEAD, and the OpenAPI
    document keeps documenting GET only. A copied scope travels down, so the
    access log and the server still see the request as the HEAD it was. The
    copy also records the original method, for the one route that must not
    start an endless stream for a HEAD (the job event stream).
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] == "HEAD":
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                scope = {**scope, "method": "GET", "hugging_raid_original_method": "HEAD"}
        await self.app(scope, receive, send)


class SameOriginMutations:
    """Mutating API requests must come from the UI's own origin (M2).

    When a POST, PUT, PATCH or DELETE under ``/api/`` carries an ``Origin``
    header, its host and port must equal the request's ``Host`` header;
    otherwise the answer is the one error envelope with 403. ``Origin: null``
    is refused like any other mismatch. A request without ``Origin`` — curl,
    the tests, the owner's smoke run — passes, and GET and HEAD are never
    checked. This is not CORS: no cross-origin request is ever allowed, and no
    CORS headers are ever added.

    It also works under ``make dev``: the Vite proxy on :5173 forwards ``/api``
    to :8000 without rewriting the Host header, so origin and host still match.
    """

    _MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["method"] in self._MUTATING_METHODS:
            path = scope.get("path", "")
            if path == "/api" or path.startswith("/api/"):
                headers = Headers(scope=scope)
                origin = headers.get("origin")
                if origin is not None and _origin_host(origin) != headers.get("host"):
                    response: Response = envelope_response(
                        403, "mutating requests must come from the UI's own origin"
                    )
                    await response(scope, receive, send)
                    return
        await self.app(scope, receive, send)


def _origin_host(origin: str) -> str | None:
    """The ``host[:port]`` an ``Origin`` header names, lower-cased.

    ``Origin: null`` and anything unparsable have no host, so they can never
    equal the request's own Host header.
    """
    try:
        netloc = urlsplit(origin).netloc
    except ValueError:
        return None
    return netloc.lower() if netloc else None


def create_app(
    settings: Settings | None = None,
    *,
    extra_routers: Sequence[APIRouter] = (),
    hub_client: HubClient | None = None,
    sleeper: Sleeper | None = None,
    disk_usage: DiskUsageProbe | None = None,
    clock: Clock | None = None,
) -> FastAPI:
    """Build the application: the API first, the frontend catch-all last.

    ``extra_routers`` are registered between the two. Routes added to the app
    after ``create_app`` returns would never be reached, because the
    catch-all claims every path; anything that serves routes must come in
    through here.

    ``hub_client``, ``sleeper``, ``disk_usage`` and ``clock`` are the seams the tests
    swap. Without them the manager gets a lazy factory for the real Hub
    client (``jobs.worker.real_client_factory``), which imports nothing until
    a job first needs it.
    """
    configured = settings if settings is not None else Settings()
    configure_logging(configured.log_level, configured.access_log)

    client_factory: Callable[[], HubClient]
    if hub_client is not None:
        supplied = hub_client

        def client_factory() -> HubClient:
            return supplied

    else:
        client_factory = real_client_factory(configured.hf_home)
    manager = JobManager(
        configured, client_factory, sleeper=sleeper, disk_usage=disk_usage, clock=clock
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        # A restart re-enqueues what a kill -9 left in_progress (M1
        # done-when), and only then may the first periodic check run.
        resumed = await manager.resume_all()
        # One real scan of the archive root at every start (D29): from here on
        # the library is read from copies under /config, and this makes them.
        scanned = await asyncio.to_thread(
            refresh_all_copies, configured.models_root, configured.config_dir
        )
        logger.info("startup scan: %d model directories on the archive root", len(scanned.models))
        periodic: asyncio.Task[None] | None = None
        # The download hours (D31): one tick now, then whenever the clock or
        # the saved hours can change what is allowed to run.
        schedule = asyncio.create_task(manager.schedule_loop(), name="download-hours")
        periodic_setting = (
            f"every {configured.update_check_hours:.1f} hours"
            if configured.update_check_hours > 0
            else "off"
        )
        logger.info(
            "startup: hugging-raid %s, models=%s, config=%s, log level=%s, "
            "periodic update check=%s, resumed jobs=%d",
            hugging_raid.__version__,
            configured.models_root,
            configured.config_dir,
            configured.log_level,
            periodic_setting,
            resumed,
        )
        if configured.update_check_hours > 0:
            # One check at startup, then one every N hours (D28); the same
            # in-process mechanism as the manual check, and cancelled here.
            periodic = asyncio.create_task(
                manager.periodic_check_loop(configured.update_check_hours),
                name="periodic-update-check",
            )
        try:
            yield
        finally:
            schedule.cancel()
            if periodic is not None:
                periodic.cancel()
            await manager.shutdown()
            await asyncio.gather(schedule, return_exceptions=True)
            if periodic is not None:
                await asyncio.gather(periodic, return_exceptions=True)
            logger.info("shutdown: hugging-raid stopped")

    application = FastAPI(
        title="hugging-raid",
        version=hugging_raid.__version__,
        summary="An archival copy of Hugging Face models on local disk, with a small web UI.",
        lifespan=lifespan,
    )

    register_error_handlers(application)
    application.add_middleware(HeadIsGetOnApi)
    application.add_middleware(SameOriginMutations)
    application.state.settings = configured
    application.state.jobs = manager
    # ERROR_RESPONSES makes the documented 422 of every operation the envelope
    # the API really answers.
    application.include_router(api_router, responses=ERROR_RESPONSES)
    for router in extra_routers:
        application.include_router(router, responses=ERROR_RESPONSES)
    # Last: every path no API route claimed may be a client-side route of the
    # single-page frontend. Nothing under /api/ falls back to index.html.
    application.include_router(frontend_router(configured.static_dir))
    return application


app = create_app()
