"""The application's own console lines: facts, levels and quiet access noise.

Every family asserted here is offline: worker and API tests use the scripted
Hub, and startup is driven through FastAPI's test client. The exact durations
are irrelevant, so the assertions check their presence rather than a number.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from huggingface_hub.errors import HfHubHTTPError

import hugging_raid
from hugging_raid.archive.manifest import HubBlock, UpstreamFile
from hugging_raid.archive.scanner import scan_library
from hugging_raid.hub.client import RealHubClient
from hugging_raid.hub.contract import (
    HubError,
    HubSearchResult,
    HubUnreachable,
    HubUpstream,
    RateLimited,
    RepositoryGone,
)
from hugging_raid.jobs.state import new_job_state, write_job_state
from hugging_raid.jobs.worker import JobManager, Sleeper
from hugging_raid.logging_setup import UVICORN_LOGGER_NAMES, configure_logging
from hugging_raid.main import create_app
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import FakeHubClient, InstantSleeper, fake_disk_usage
from tests.test_hub_client import FakeApi, _response
from tests.test_scanner import complete_model, make_manifest

FREE = 10**12
SHA = "1" * 40
NEW_SHA = "2" * 40
NAME = "org--model"
FILE = "model.bin"
FILE_BYTES = b"0" * 64
DURATION = re.compile(r"duration=[0-9]+\.[0-9]+s")


@pytest.fixture
def restore_console_logging() -> Iterator[None]:
    """Restore everything ``configure_logging`` owns, including its filters."""
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    # Take pytest's handlers out before the test configures logging: otherwise
    # ``configure_logging`` would close them, and restoring a closed handler
    # would turn every later log call into a logging error.
    for handler in saved_handlers:
        root.removeHandler(handler)
    uvicorn_loggers = [logging.getLogger(name) for name in UVICORN_LOGGER_NAMES]
    saved_uvicorn = [
        (logger.handlers[:], logger.filters[:], logger.propagate, logger.level)
        for logger in uvicorn_loggers
    ]
    saved_libraries = {
        name: logging.getLogger(name).level for name in ("httpx2", "huggingface_hub")
    }
    try:
        yield
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
            if getattr(handler, "hugging_raid_redacting_handler", False):
                handler.close()
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
        for logger, (handlers, filters, propagate, level) in zip(
            uvicorn_loggers, saved_uvicorn, strict=True
        ):
            logger.handlers[:] = handlers
            logger.filters[:] = filters
            logger.propagate = propagate
            logger.setLevel(level)
        for name, level in saved_libraries.items():
            logging.getLogger(name).setLevel(level)


def make_settings(tmp_path: Path, **overrides: object) -> Settings:
    """Hermetic settings, with the console at INFO unless a test says otherwise."""
    values: dict[str, object] = {
        "models_root": tmp_path / "models",
        "config_dir": tmp_path / "config",
        "hf_home": tmp_path / "hf",
        "static_dir": tmp_path / "static",
        "log_level": "WARNING",
    }
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def make_manager(tmp_path: Path, client: FakeHubClient) -> JobManager:
    """A manager around a scripted Hub and an instant clock."""
    sleeper: Sleeper = InstantSleeper()
    return JobManager(
        make_settings(tmp_path),
        lambda: client,
        sleeper=sleeper,
        disk_usage=fake_disk_usage(FREE),
    )


async def finish(manager: JobManager, repo_id: str = "org/model") -> None:
    """Wait for one job task to reach whatever its outcome is."""
    task = manager._tasks[repo_id]
    await asyncio.wait_for(task, timeout=5)


async def mid_file(manager: JobManager) -> None:
    """Wait until the download is genuinely inside its first chunk."""
    while True:
        view = manager.job_view("org/model")
        if view is not None and view.current_file == FILE and view.current_file_bytes > 0:
            return
        await asyncio.sleep(0)


def messages(caplog: pytest.LogCaptureFixture) -> list[str]:
    """The captured messages, without level or logger names."""
    return caplog.messages


def test_a_search_line_names_the_query_count_and_duration(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    manager = make_manager(tmp_path, FakeHubClient(search_results=[HubSearchResult(repo_id="o/m")]))
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        await manager.search("tiny bert", 20)

    asyncio.run(run())

    (line,) = messages(caplog)
    assert line.startswith("hub search: query=tiny bert, results=1, duration=")
    assert DURATION.search(line) is not None


def test_a_prepare_line_names_the_repository_files_bytes_and_short_sha(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = FakeHubClient(files={FILE: FILE_BYTES}, sha=SHA)
    manager = make_manager(tmp_path, client)
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        await manager.prepare("org/model")

    asyncio.run(run())

    assert messages(caplog) == [
        f"hub prepare: repository=org/model, revision={SHA[:12]}, files=1, bytes=64"
    ]


def test_a_job_logs_start_each_file_and_completion(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    manager = make_manager(tmp_path, FakeHubClient(files={FILE: FILE_BYTES}, sha=SHA))
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        await manager.start("org/model")
        await finish(manager)

    asyncio.run(run())

    start, file_done, complete = messages(caplog)
    assert start == (
        f"archive job started: repository=org/model, revision={SHA[:12]}, files=1, bytes=64"
    )
    assert file_done == f"archive file complete: repository=org/model, path={FILE}, bytes=64"
    assert complete.startswith(
        f"archive job complete: repository=org/model, revision={SHA[:12]}, files=1, "
        "bytes=64, duration="
    )
    assert complete.endswith(", manifest=hugging-raid.manifest.json")
    assert DURATION.search(complete) is not None


def test_an_update_job_logs_that_it_is_an_update(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    complete_model(tmp_path / "models", make_manifest(files=[("old.bin", 10)]))
    manager = make_manager(tmp_path, FakeHubClient(files={"new.bin": b"n" * 12}, sha=NEW_SHA))
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        await manager.start_update(NAME)
        await finish(manager)

    asyncio.run(run())

    assert messages(caplog)[0] == (
        f"update job started: repository=org/model, revision={NEW_SHA[:12]}, files=1, bytes=12"
    )
    assert messages(caplog)[-1].startswith(
        f"update job complete: repository=org/model, revision={NEW_SHA[:12]}, files=1, "
        "bytes=12, duration="
    )


def test_a_resumed_job_names_where_it_resumes_from(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    (root / NAME).mkdir(parents=True)
    state = new_job_state(
        repo_id="org/model",
        requested_revision="main",
        revision=SHA,
        upstream=[UpstreamFile(path=FILE, size=64)],
        hub=HubBlock(),
    )
    state.selected_files[0].status = "done"
    write_job_state(config, state)
    manager = make_manager(tmp_path, FakeHubClient(files={FILE: FILE_BYTES}, sha=SHA))
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        assert await manager.resume_all() == 1
        await finish(manager)

    asyncio.run(run())

    assert messages(caplog)[0] == (
        f"resumed job: repository=org/model, revision={SHA[:12]}, files done=1, files total=1"
    )


def test_an_owner_cancelled_job_is_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    gate = threading.Event()
    client = FakeHubClient(files={FILE: FILE_BYTES}, sha=SHA, gate_file=FILE, gate=gate)
    manager = make_manager(tmp_path, client)
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        await manager.start("org/model")
        await mid_file(manager)
        assert await manager.cancel("org/model") == "cancelling"
        gate.set()
        await finish(manager)

    asyncio.run(run())

    assert messages(caplog)[-1] == (
        f"archive job cancelled: repository=org/model, revision={SHA[:12]}, "
        "files done=0, files total=1"
    )
    assert caplog.records[-1].levelno == logging.WARNING


def test_a_failed_job_is_a_warning_with_its_reason(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client = FakeHubClient(
        files={FILE: FILE_BYTES},
        sha=SHA,
        download_failures={FILE: [HubError("the Hub refused the file")]},
    )
    manager = make_manager(tmp_path, client)
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        await manager.start("org/model")
        await finish(manager)

    asyncio.run(run())

    failure = messages(caplog)[-1]
    assert failure.startswith(
        f"archive job failed: repository=org/model, revision={SHA[:12]}, "
        "files done=0, files total=1, reason=downloading 'model.bin' failed after 1 "
        "attempt(s) (network): the Hub refused the file"
    )
    assert caplog.records[-1].levelno == logging.WARNING


def test_the_library_scan_warns_about_a_skipped_entry(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = tmp_path / "models"
    root.mkdir()
    target = tmp_path / "target"
    target.mkdir()
    (root / "linked--model").symlink_to(target)
    caplog.set_level(logging.INFO, logger="hugging_raid.archive.scanner")

    result = scan_library(root, tmp_path / "config")

    assert result.skipped == ["linked--model"]
    assert messages(caplog) == ["library scan skipped linked--model: it is a symlink"]
    assert caplog.records[0].levelno == logging.WARNING


def test_an_update_check_logs_current_and_available_answers(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = tmp_path / "models"
    complete_model(root, make_manifest(repo_id="org/model"))
    complete_model(root, make_manifest(repo_id="org/other"))
    client = FakeHubClient(
        upstreams={
            "org/model": HubUpstream(revision=SHA),
            "org/other": HubUpstream(revision=NEW_SHA),
        }
    )
    manager = make_manager(tmp_path, client)
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        assert await manager.check_updates(None) == 2
        task = manager._check_task
        assert task is not None
        await asyncio.wait_for(task, timeout=5)

    asyncio.run(run())

    assert messages(caplog)[0] == "update check started: models=2"
    assert "update check current: model=org--model, revision=111111111111" in messages(caplog)
    assert (
        "update check available: model=org--other, old revision=111111111111, "
        "new revision=222222222222" in messages(caplog)
    )
    finish_line = messages(caplog)[-1]
    assert finish_line.startswith("update check complete: checked=2, failures=0, duration=")
    assert DURATION.search(finish_line) is not None


def test_an_update_check_warns_for_each_failure_status(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    root = tmp_path / "models"
    for repo_id in ("org/model", "org/other", "org/third"):
        complete_model(root, make_manifest(repo_id=repo_id))
    client = FakeHubClient(
        upstream_failures={
            "org/model": [RepositoryGone("gone")],
            "org/other": [RateLimited("rate limited")],
            "org/third": [HubUnreachable("offline")],
        }
    )
    manager = make_manager(tmp_path, client)
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        assert await manager.check_updates(None) == 3
        task = manager._check_task
        assert task is not None
        await asyncio.wait_for(task, timeout=5)

    asyncio.run(run())

    warnings = [message for message in messages(caplog) if message.startswith("update check")]
    assert "update check failed: model=org--model, reason=gone" in warnings
    assert "update check failed: model=org--other, reason=rate_limited" in warnings
    assert "update check failed: model=org--third, reason=unreachable" in warnings
    assert warnings[-1].startswith("update check complete: checked=3, failures=3, duration=")
    failure_records = [record for record in caplog.records if record.levelno == logging.WARNING]
    assert len(failure_records) == 3


def test_a_periodic_tick_that_cannot_start_is_a_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    manager = make_manager(tmp_path, FakeHubClient())
    caplog.set_level(logging.INFO, logger="hugging_raid.jobs.worker")

    async def run() -> None:
        blocking = asyncio.create_task(asyncio.sleep(10))
        manager._check_task = blocking

        async def stop(_: float) -> None:
            raise asyncio.CancelledError

        manager._sleeper = stop
        try:
            with pytest.raises(asyncio.CancelledError):
                await manager.periodic_check_loop(1)
        finally:
            blocking.cancel()
            await asyncio.gather(blocking, return_exceptions=True)

    asyncio.run(run())

    assert messages(caplog) == [
        "the periodic update check could not start: an update check is already running"
    ]
    assert caplog.records[0].levelno == logging.WARNING


def test_edits_are_logged_by_field_names_and_reset_by_model(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    restore_console_logging: None,
) -> None:
    complete_model(tmp_path / "models", make_manifest())
    app = create_app(
        make_settings(tmp_path, log_level="INFO"),
        hub_client=FakeHubClient(),
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(FREE),
    )
    logging.getLogger().addHandler(caplog.handler)
    caplog.set_level(logging.INFO)

    with TestClient(app) as client:
        saved = client.put(f"/api/models/{NAME}/edits", json={"format": ["gguf"]})
        reset = client.delete(f"/api/models/{NAME}/edits")

    assert saved.status_code == 200
    assert reset.status_code == 200
    assert "edits saved: model=org--model, fields=format" in messages(caplog)
    assert "edits reset: model=org--model" in messages(caplog)


def test_startup_and_shutdown_carry_the_life_of_the_app(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    restore_console_logging: None,
) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    (root / NAME).mkdir(parents=True)
    write_job_state(
        config,
        new_job_state(
            repo_id="org/model",
            requested_revision="main",
            revision=SHA,
            upstream=[UpstreamFile(path=FILE, size=64)],
            hub=HubBlock(),
        ),
    )
    app = create_app(
        make_settings(tmp_path, log_level="INFO", update_check_hours=2.0),
        hub_client=FakeHubClient(files={FILE: FILE_BYTES}, sha=SHA),
        disk_usage=fake_disk_usage(FREE),
    )
    logging.getLogger().addHandler(caplog.handler)
    caplog.set_level(logging.INFO)

    with TestClient(app) as client:
        assert client.get("/api/health").status_code == 200

    console = messages(caplog)
    assert (
        f"startup: hugging-raid {hugging_raid.__version__}, models={root}, config={config}, "
        "log level=INFO, periodic update check=every 2.0 hours, resumed jobs=1" in console
    )
    assert "shutdown: hugging-raid stopped" in console


def test_a_hub_failure_that_answers_502_names_the_library_error(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    restore_console_logging: None,
) -> None:
    error = HfHubHTTPError("the Hub burst into flames", response=_response(502))
    hub = RealHubClient(tmp_path / "hf", api_factory=lambda: FakeApi(search_error=error))
    app = create_app(
        make_settings(tmp_path, log_level="INFO"),
        hub_client=hub,
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(FREE),
    )
    logging.getLogger().addHandler(caplog.handler)
    caplog.set_level(logging.INFO)

    with TestClient(app) as client:
        response = client.get("/api/hub/search", params={"q": "tiny bert"})

    assert response.status_code == 502
    console = messages(caplog)
    assert (
        "hub call failed: operation=search, query=tiny bert, error=HfHubHTTPError: "
        "the Hub burst into flames" in console
    )


def _emit_access_line(path: str, method: str = "GET", status: int = 200) -> None:
    """One line in uvicorn's own argument shape."""
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "127.0.0.1",
        method,
        path,
        "1.1",
        status,
    )


@pytest.mark.parametrize(
    ("method", "path", "status", "expected"),
    [
        ("POST", "/api/models", 202, True),
        ("GET", "/api/no-such-model", 404, True),
        ("GET", "/no-such-page", 404, True),
        ("GET", "/", 200, False),
        ("GET", "/assets/app-123.js", 200, False),
        ("GET", "/api/models", 200, False),
        ("GET", "/api/health", 200, False),
        ("GET", "/api/jobs/org/model/events", 200, False),
        ("GET", "/api/updates/check", 200, False),
    ],
)
def test_the_quiet_access_log_keeps_the_lines_that_matter(
    restore_console_logging: None,
    capfd: pytest.CaptureFixture[str],
    method: str,
    path: str,
    status: int,
    expected: bool,
) -> None:
    configure_logging("INFO", "quiet")
    _emit_access_line(path, method, status)

    stderr = capfd.readouterr().err
    assert (path in stderr) is expected


def test_full_access_logging_keeps_every_line(
    restore_console_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO", "full")
    paths = ["/", "/assets/app-123.js", "/api/models", "/api/health", "/api/jobs/o/m/events"]
    for path in paths:
        _emit_access_line(path)
    _emit_access_line("/api/models", method="POST", status=202)
    _emit_access_line("/no-such-page", status=404)

    stderr = capfd.readouterr().err
    for path in [*paths, "/api/models", "/no-such-page"]:
        assert path in stderr


def test_the_hub_library_info_lines_are_silenced(
    restore_console_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging("INFO", "quiet")

    logging.getLogger("httpx2").info("request sent")
    logging.getLogger("huggingface_hub").info("metadata fetched")
    logging.getLogger("huggingface_hub").warning("the library warned")

    stderr = capfd.readouterr().err
    assert "request sent" not in stderr
    assert "metadata fetched" not in stderr
    assert "the library warned" in stderr


def test_the_access_log_setting_accepts_the_environment_case(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HFRAID_ACCESS_LOG", "FULL")
    monkeypatch.setenv("HFRAID_MODELS_ROOT", str(tmp_path / "models"))

    assert Settings().access_log == "full"
