"""The update check: one task, sequential Hub calls, records under /config.

Every test drives a ``JobManager`` with a scripted ``FakeHubClient`` and an
instant sleeper, so the whole of M5's backend runs offline and fast: the five
records, the kept-previous rule, the skip of a model with a running job, the
refusal of a second concurrent check, the half-second pause, progress
polling, and shutdown. The archive tree is hashed before and after, because a
check must never touch it (D28).
"""

from __future__ import annotations

import asyncio
import hashlib
import threading
from pathlib import Path

import pytest

from hugging_raid.archive.paths import InvalidModelDirName
from hugging_raid.archive.updates import UpdateRecord, read_update, write_update
from hugging_raid.hub.contract import (
    HubError,
    HubUnreachable,
    HubUpstream,
    RateLimited,
    RepositoryGone,
)
from hugging_raid.jobs.worker import CheckAlreadyRunning, JobManager, JobNotFound
from tests.fixtures.fake_hub import FakeHubClient, InstantSleeper
from tests.test_scanner import complete_model, make_manifest
from tests.test_worker import make_manager

SHA = "1" * 40
NEW_SHA = "2" * 40
GGUF = "model-q4_k_m.gguf"


def _complete_models(root: Path, repo_ids: list[str]) -> None:
    """One complete archive per repository id, in the given order."""
    for repo_id in repo_ids:
        complete_model(root, make_manifest(repo_id=repo_id))


def _tree_digest(root: Path) -> dict[str, str]:
    """Every file under *root* as ``relative path -> sha256``, nothing else."""
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


async def _check_task(manager: JobManager) -> None:
    """Await the running check task; mypy needs the None check as well."""
    task = manager._check_task
    assert task is not None
    await task


def test_the_check_writes_each_of_the_five_records(tmp_path: Path) -> None:
    _complete_models(tmp_path / "models", ["org/a", "org/b", "org/c", "org/d", "org/e"])
    client = FakeHubClient(
        upstreams={
            "org/a": HubUpstream(revision=SHA),
            "org/b": HubUpstream(
                revision=NEW_SHA,
                downloads=7,
                likes=8,
                created_at="2025-06-01T08:00:00.000Z",
                last_modified="2026-11-01T10:00:00.000Z",
            ),
        },
        upstream_failures={
            "org/c": [RepositoryGone("the Hub no longer has it")],
            "org/d": [RateLimited("slow down")],
            "org/e": [HubUnreachable("no route")],
        },
    )
    sleeper = InstantSleeper()
    manager = make_manager(tmp_path, client, sleeper)
    before = _tree_digest(tmp_path / "models")

    async def run() -> None:
        assert await manager.check_updates(None) == 5
        await _check_task(manager)

    asyncio.run(run())

    expected: dict[str, tuple[str, str | None, str | None]] = {
        "org--a": ("current", SHA, None),
        "org--b": ("update_available", NEW_SHA, None),
        "org--c": ("gone", None, "repository_gone"),
        "org--d": ("rate_limited", None, "rate_limited"),
        "org--e": ("unreachable", None, "hub_unreachable"),
    }
    for dir_name, (status, revision, error) in expected.items():
        record = read_update(tmp_path / "config", dir_name)
        assert record is not None, f"{dir_name} must have a record"
        assert record.status == status
        assert record.upstream_revision == revision
        assert record.error == error
        assert record.requested_revision == "main"
        assert record.checked_at.endswith("Z")
    facts = read_update(tmp_path / "config", "org--b")
    assert facts is not None and (
        facts.downloads,
        facts.likes,
        facts.created_at,
        facts.last_modified,
    ) == (
        7,
        8,
        "2025-06-01T08:00:00.000Z",
        "2026-11-01T10:00:00.000Z",
    )
    assert client.upstream_log == [
        ("org/a", "main"),
        ("org/b", "main"),
        ("org/c", "main"),
        ("org/d", "main"),
        ("org/e", "main"),
    ]
    assert sleeper.slept == [0.5, 0.5, 0.5, 0.5]
    progress = manager.check_progress()
    assert (progress.running, progress.done, progress.total, progress.failures) == (
        False,
        5,
        5,
        3,
    )
    assert _tree_digest(tmp_path / "models") == before
    assert before


@pytest.mark.parametrize(
    ("failure", "status", "error"),
    [
        (RepositoryGone("the Hub no longer has it"), "gone", "repository_gone"),
        (RateLimited("slow down"), "rate_limited", "rate_limited"),
        (HubUnreachable("no route"), "unreachable", "hub_unreachable"),
    ],
)
def test_a_failure_keeps_the_previous_revision_and_facts(
    tmp_path: Path, failure: HubError, status: str, error: str
) -> None:
    _complete_models(tmp_path / "models", ["org/model"])
    write_update(
        tmp_path / "config",
        "org--model",
        UpdateRecord(
            status="update_available",
            checked_at="2026-12-01T00:00:00.000Z",
            requested_revision="main",
            upstream_revision=NEW_SHA,
            downloads=7,
            likes=8,
            created_at="2025-06-01T08:00:00.000Z",
            last_modified="2026-11-01T10:00:00.000Z",
        ),
    )
    client = FakeHubClient(upstream_failures={"org/model": [failure]})
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        assert await manager.check_updates(None) == 1
        await _check_task(manager)

    asyncio.run(run())

    record = read_update(tmp_path / "config", "org--model")
    assert record is not None
    assert record.status == status
    assert record.error == error
    assert record.upstream_revision == NEW_SHA
    assert (record.downloads, record.likes, record.created_at, record.last_modified) == (
        7,
        8,
        "2025-06-01T08:00:00.000Z",
        "2026-11-01T10:00:00.000Z",
    )
    assert record.checked_at > "2026-12-01T00:00:00.000Z"
    assert manager.check_progress().failures == 1


def test_a_model_whose_job_is_running_is_skipped(tmp_path: Path) -> None:
    _complete_models(tmp_path / "models", ["org/model", "org/other"])
    gate = threading.Event()
    client = FakeHubClient(
        repo_id="org/model",
        sha=NEW_SHA,
        files={GGUF: b"new" * 5},
        gate_file=GGUF,
        gate=gate,
        upstreams={"org/other": HubUpstream(revision=NEW_SHA)},
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start_update("org--model", "main", [GGUF])
        while not manager.running_for_dir("org--model"):
            await asyncio.sleep(0)
        assert await manager.check_updates(None) == 1
        await _check_task(manager)
        manager._cancel_requested.add("org/model")
        gate.set()
        await manager._tasks["org/model"]

    asyncio.run(run())

    assert client.upstream_log == [("org/other", "main")]
    assert read_update(tmp_path / "config", "org--other") is not None
    assert read_update(tmp_path / "config", "org--model") is None


def test_a_second_concurrent_check_is_refused(tmp_path: Path) -> None:
    _complete_models(tmp_path / "models", ["org/model", "org/other"])
    gate = threading.Event()
    client = FakeHubClient(
        upstreams={
            "org/model": HubUpstream(revision=SHA),
            "org/other": HubUpstream(revision=NEW_SHA),
        },
        upstream_gate=gate,
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        assert await manager.check_updates(None) == 2
        await asyncio.sleep(0)  # let the first call reach the gate
        assert manager._tasks == {}  # a check is not a job: no registry entry
        assert manager.job_view("org/model") is None
        progress = manager.check_progress()
        assert (progress.running, progress.done, progress.total, progress.failures) == (
            True,
            0,
            2,
            0,
        )
        with pytest.raises(CheckAlreadyRunning):
            await manager.check_updates(None)
        with pytest.raises(CheckAlreadyRunning):
            await manager.check_updates(["org--model"])
        gate.set()
        await _check_task(manager)

    asyncio.run(run())

    progress = manager.check_progress()
    assert (progress.running, progress.done, progress.total) == (False, 2, 2)


def test_a_named_check_refuses_unknown_and_incomplete_models(tmp_path: Path) -> None:
    _complete_models(tmp_path / "models", ["org/model"])
    (tmp_path / "models" / "org--half").mkdir()
    real = tmp_path / "elsewhere"
    real.mkdir()
    (tmp_path / "models" / "org--linked").symlink_to(real)
    manager = make_manager(tmp_path, FakeHubClient())

    async def run() -> None:
        with pytest.raises(JobNotFound, match="no-such-model"):
            await manager.check_updates(["no-such-model"])
        with pytest.raises(JobNotFound, match="org--half"):
            await manager.check_updates(["org--half"])
        with pytest.raises(JobNotFound, match="org--linked"):
            await manager.check_updates(["org--linked"])
        with pytest.raises(InvalidModelDirName):
            await manager.check_updates(["../evil"])
        assert await manager.check_updates(["org--model"]) == 1
        await _check_task(manager)

    asyncio.run(run())


def test_an_empty_library_queues_nothing(tmp_path: Path) -> None:
    manager = make_manager(tmp_path, FakeHubClient())

    async def run() -> None:
        assert await manager.check_updates(None) == 0

    asyncio.run(run())

    progress = manager.check_progress()
    assert (progress.running, progress.done, progress.total, progress.failures) == (
        False,
        0,
        0,
        0,
    )
    assert manager._check_task is None


def test_shutdown_cancels_a_running_check_and_writes_nothing(tmp_path: Path) -> None:
    _complete_models(tmp_path / "models", ["org/model"])
    gate = threading.Event()
    client = FakeHubClient(
        upstreams={"org/model": HubUpstream(revision=NEW_SHA)},
        upstream_gate=gate,
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        assert await manager.check_updates(None) == 1
        await asyncio.sleep(0)  # the call is now waiting on the gate
        assert manager.check_progress().running is True
        await manager.shutdown()
        assert manager.check_progress().running is False
        gate.set()  # release the worker thread the cancellation could not reach

    asyncio.run(run())

    assert read_update(tmp_path / "config", "org--model") is None


class _YieldingSleeper:
    """Records every pause and yields once, so a loop can be stopped between ticks.

    ``InstantSleeper`` would starve the event loop here: the periodic loop's
    sleep would return without ever suspending, and nothing else could run.
    """

    def __init__(self) -> None:
        self.slept: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.slept.append(seconds)
        await asyncio.sleep(0)


def test_a_periodic_tick_while_a_check_runs_is_skipped_not_fatal(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    _complete_models(tmp_path / "models", ["org/model"])
    gate = threading.Event()
    client = FakeHubClient(
        upstreams={"org/model": HubUpstream(revision=NEW_SHA)},
        upstream_gate=gate,
    )
    sleeper = _YieldingSleeper()
    manager = make_manager(tmp_path, client, sleeper)

    async def run() -> None:
        assert await manager.check_updates(None) == 1
        await asyncio.sleep(0)  # the manual check is now waiting on the gate
        periodic = asyncio.create_task(manager.periodic_check_loop(1.0))
        await asyncio.sleep(0)  # one tick: refused, because a check is running
        periodic.cancel()
        with pytest.raises(asyncio.CancelledError):
            await periodic
        gate.set()
        await _check_task(manager)

    asyncio.run(run())

    assert client.upstream_log == [("org/model", "main")]
    assert any("could not start" in record.message for record in caplog.records)
