"""The job worker: the nine steps of MILESTONES.md section 5, against a fake Hub.

Every test drives a ``JobManager`` with a ``FakeHubClient`` scripted from a
table (``tests/fixtures/fake_hub.py``), an instant sleeper and a fake disk, so
the whole of section 5 runs offline and fast: happy path and partial
selection, retry with backoff and its limits, cancel, resume after a simulated
``kill -9``, the space check, the step-3 rejection, collisions, and the
completion gate including a symlink (rule 1). A failed or cancelled job never
leaves a manifest.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import threading
from pathlib import Path
from typing import Any

import pytest

import hugging_raid
from hugging_raid.archive.manifest import (
    MANIFEST_NAME,
    HubBlock,
    manifest_path,
    read_manifest,
)
from hugging_raid.archive.scanner import scan_library
from hugging_raid.hub.contract import AccessDenied, HubServerError, RateLimited
from hugging_raid.jobs.state import JobFile, read_job_state, state_path
from hugging_raid.jobs.worker import (
    BACKOFF_SECONDS,
    MAX_ATTEMPTS,
    AlreadyArchived,
    DirectoryCollision,
    InvalidSelection,
    JobAlreadyRunning,
    JobError,
    JobManager,
    JobView,
    ManifestNameConflict,
    NotEnoughSpace,
    PrepareResult,
    Sleeper,
)
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import (
    FakeHubClient,
    InstantSleeper,
    ProcessKilled,
    fake_disk_usage,
)

FREE = 10**12
FILE_A, FILE_B = "model-00001.safetensors", "model-00002.safetensors"
TWO_FILES = {FILE_A: b"a" * 40, FILE_B: b"b" * 40}


def make_settings(tmp_path: Path) -> Settings:
    """Hermetic settings: every path inside *tmp_path*, nothing from the environment."""
    return Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
    )


def make_manager(
    tmp_path: Path,
    client: FakeHubClient,
    sleeper: Sleeper | None = None,
    *,
    free: int = FREE,
    workers: int | None = None,
) -> JobManager:
    settings = make_settings(tmp_path)
    if workers is not None:
        settings.download_workers = workers
    return JobManager(
        settings,
        lambda: client,
        sleeper=sleeper if sleeper is not None else InstantSleeper(),
        disk_usage=fake_disk_usage(free),
    )


def state_on_disk(manager: JobManager) -> Any:
    return read_job_state(state_path(manager.settings.config_dir, "org/model"))


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


async def run_to_completion(manager: JobManager, repo_id: str = "org/model") -> None:
    """Wait for the job of *repo_id* to finish, cancelled, failed or complete."""
    task = manager._tasks[repo_id]
    await asyncio.wait_for(task, timeout=10)


async def until_mid_file(manager: JobManager, name: str, repo_id: str = "org/model") -> None:
    """Wait until the running job is genuinely mid-download of *name*.

    ``current_file`` alone is set before the download thread starts; waiting
    for bytes as well means the first chunk has been reported (and, one tick
    later, written), so a cancel lands inside the file, not before it.
    """
    while True:
        view = manager.job_view(repo_id)
        if view is not None and view.current_file == name and view.current_file_bytes > 0:
            return
        await asyncio.sleep(0)


def test_happy_path_writes_the_manifest_exactly_per_contract(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES, sha="3" * 40)
    hub_block = HubBlock(license="apache-2.0", pipeline_tag="text-generation", tags=["x"])
    client.hub = hub_block
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    model_dir = tmp_path / "models" / "org--model"
    manifest = read_manifest(model_dir)
    assert manifest is not None, "a finished job must leave a readable manifest"
    assert manifest.repo_id == "org/model"
    assert manifest.requested_revision == "main"
    assert manifest.revision == "3" * 40
    assert manifest.state == "complete"
    assert [(f.path, f.size) for f in manifest.upstream_files] == [
        (FILE_A, 40),
        (FILE_B, 40),
    ]
    assert [(f.path, f.size, f.sha256) for f in manifest.files] == [
        (FILE_A, 40, sha256_of(TWO_FILES[FILE_A])),
        (FILE_B, 40, sha256_of(TWO_FILES[FILE_B])),
    ]
    assert manifest.total_size == 80
    assert manifest.hub == hub_block
    assert manifest.tool.version == hugging_raid.__version__
    assert manifest.tool.huggingface_hub == "2.4.0"
    # The job state is gone, and the library lists the model as complete.
    assert state_on_disk(manager) is None
    (summary,) = scan_library(tmp_path / "models", tmp_path / "config").models
    assert summary.state == "complete"
    assert summary.total_size == 80
    assert client.download_log == [FILE_A, FILE_B]


def test_partial_selection_archives_less_than_upstream(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model", selected_files=[FILE_B])
        await run_to_completion(manager)

    asyncio.run(run())

    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    assert [f.path for f in manifest.files] == [FILE_B]
    assert [f.path for f in manifest.upstream_files] == [FILE_A, FILE_B]
    (summary,) = scan_library(tmp_path / "models", tmp_path / "config").models
    assert summary.partial is True


def test_retryable_errors_back_off_then_succeed(tmp_path: Path) -> None:
    client = FakeHubClient(
        files=TWO_FILES,
        download_failures={FILE_A: [RateLimited("slow down"), HubServerError("boom", 503)]},
    )
    sleeper = InstantSleeper()
    manager = make_manager(tmp_path, client, sleeper)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.attempts(FILE_A) == 3
    assert sleeper.slept == [BACKOFF_SECONDS[0], BACKOFF_SECONDS[1]]
    assert read_manifest(tmp_path / "models" / "org--model") is not None


def test_attempts_running_out_fails_the_job_without_a_manifest(tmp_path: Path) -> None:
    client = FakeHubClient(
        files=TWO_FILES,
        download_failures={FILE_A: [HubServerError("down", 500)] * MAX_ATTEMPTS},
    )
    sleeper = InstantSleeper()
    manager = make_manager(tmp_path, client, sleeper)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.attempts(FILE_A) == MAX_ATTEMPTS
    assert sleeper.slept == list(BACKOFF_SECONDS)
    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert FILE_A in (state.error or "")
    assert read_manifest(tmp_path / "models" / "org--model") is None
    (summary,) = scan_library(tmp_path / "models", tmp_path / "config").models
    assert summary.state == "incomplete"


def test_access_denied_fails_the_job_immediately(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES, download_failures={FILE_A: [AccessDenied("gated")]})
    sleeper = InstantSleeper()
    manager = make_manager(tmp_path, client, sleeper)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.attempts(FILE_A) == 1
    # Files download side by side (``download_workers``), so file two may have
    # started before file one was refused; nothing is fetched a second time.
    assert client.attempts(FILE_B) <= 1
    assert sleeper.slept == []
    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"


def test_cancel_during_the_second_file_keeps_partial_files(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(
        files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_B)
        outcome = await manager.cancel("org/model")
        assert outcome == "cancelling"
        gate.set()  # let the download continue into its next progress tick
        await run_to_completion(manager)

    asyncio.run(run())

    model_dir = tmp_path / "models" / "org--model"
    state = state_on_disk(manager)
    assert state is not None and state.status == "cancelled"
    assert read_manifest(model_dir) is None
    (summary,) = scan_library(tmp_path / "models", tmp_path / "config").models
    assert summary.state == "incomplete"
    # The finished file survived; the interrupted one is kept as it is.
    assert (model_dir / FILE_A).read_bytes() == TWO_FILES[FILE_A]
    assert (model_dir / FILE_B).exists()
    assert client.download_log == [FILE_A, FILE_B]


def test_a_cancelled_job_resumes_without_redownloading_the_finished_file(tmp_path: Path) -> None:
    gate = threading.Event()
    first = FakeHubClient(files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate)
    manager = make_manager(tmp_path, first)

    async def cancel_run() -> None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_B)
        await manager.cancel("org/model")
        gate.set()
        await run_to_completion(manager)

    asyncio.run(cancel_run())

    second = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, second)

    async def resume_run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(resume_run())

    assert second.download_log == [FILE_B], "the finished file must not be fetched again"
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    assert [f.path for f in manifest.files] == [FILE_A, FILE_B]


def test_resume_after_a_hard_kill_skips_the_finished_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hugging_raid.jobs.worker as worker_module

    hashed: list[str] = []
    real_hash = worker_module._sha256_file

    def counting_hash(path: Path) -> str:
        hashed.append(path.name)
        return real_hash(path)

    monkeypatch.setattr(worker_module, "_sha256_file", counting_hash)

    killed = FakeHubClient(files=TWO_FILES, kill_on=FILE_B)
    manager = make_manager(tmp_path, killed)

    async def first_run() -> None:
        await manager.start("org/model")
        with pytest.raises(ProcessKilled):
            await asyncio.wait_for(manager._tasks["org/model"], timeout=10)

    asyncio.run(first_run())

    # The state on disk is exactly what kill -9 leaves behind: in_progress,
    # file one done and hashed, no manifest.
    state = state_on_disk(manager)
    assert state is not None and state.status == "in_progress"
    assert read_manifest(tmp_path / "models" / "org--model") is None
    assert hashed == [FILE_A]

    fresh = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, fresh)

    async def second_run() -> None:
        resumed = await manager.resume_all()
        assert resumed == 1
        await run_to_completion(manager)

    asyncio.run(second_run())

    assert fresh.download_log == [FILE_B], "the finished file must not be fetched again"
    assert hashed == [FILE_A, FILE_B], "the finished file must not be hashed again"
    assert read_manifest(tmp_path / "models" / "org--model") is not None


def test_a_touched_finished_file_is_hashed_again_but_not_redownloaded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import hugging_raid.jobs.worker as worker_module

    hashed: list[str] = []
    real_hash = worker_module._sha256_file

    def counting_hash(path: Path) -> str:
        hashed.append(path.name)
        return real_hash(path)

    monkeypatch.setattr(worker_module, "_sha256_file", counting_hash)

    killed = FakeHubClient(files=TWO_FILES, kill_on=FILE_B)
    manager = make_manager(tmp_path, killed)

    async def first_run() -> None:
        await manager.start("org/model")
        with pytest.raises(ProcessKilled):
            await asyncio.wait_for(manager._tasks["org/model"], timeout=10)

    asyncio.run(first_run())
    os.utime(tmp_path / "models" / "org--model" / FILE_A, ns=(1, 1))  # the cache is stale now

    fresh = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, fresh)

    async def second_run() -> None:
        await manager.resume_all()
        await run_to_completion(manager)

    asyncio.run(second_run())

    assert fresh.download_log == [FILE_B], "the bytes are still right; only the hash was stale"
    assert hashed == [FILE_A, FILE_A, FILE_B], "the touched file is hashed again"
    assert read_manifest(tmp_path / "models" / "org--model") is not None


def test_too_little_space_refuses_before_anything_exists(tmp_path: Path) -> None:
    needed = sum(len(data) for data in TWO_FILES.values())
    margin = 1024**3 + round(0.05 * needed)
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client, free=needed + margin - 1)

    async def run() -> None:
        with pytest.raises(NotEnoughSpace, match="not enough space"):
            await manager.start("org/model")

    asyncio.run(run())

    assert client.download_log == []
    assert not (tmp_path / "models" / "org--model").exists()
    assert state_on_disk(manager) is None


def test_enough_space_passes_the_check(tmp_path: Path) -> None:
    needed = sum(len(data) for data in TWO_FILES.values())
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client, free=needed + 1024**3 + round(0.05 * needed))

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())
    assert read_manifest(tmp_path / "models" / "org--model") is not None


def test_a_repository_containing_our_manifest_name_is_refused_before_downloading(
    tmp_path: Path,
) -> None:
    client = FakeHubClient(files={FILE_A: b"a" * 10, MANIFEST_NAME: b"{}"})
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        with pytest.raises(ManifestNameConflict, match=MANIFEST_NAME):
            await manager.prepare("org/model")
        with pytest.raises(ManifestNameConflict):
            await manager.start("org/model")

    asyncio.run(run())

    assert client.download_log == []
    assert not (tmp_path / "models").exists()


def test_a_directory_taken_by_another_repository_is_a_collision(tmp_path: Path) -> None:
    # "a/b--c" and "a--b/c" both map to "a--b--c" (archive/paths.py).
    other = FakeHubClient(repo_id="a/b--c", files={"f": b"x"})
    manager = make_manager(tmp_path, other)

    async def run() -> None:
        await manager.start("a/b--c")
        await run_to_completion(manager, "a/b--c")

    asyncio.run(run())

    client = FakeHubClient(repo_id="a--b/c", files={"f": b"y"})
    manager = make_manager(tmp_path, client)

    async def collide() -> None:
        with pytest.raises(DirectoryCollision, match="a--b--c"):
            await manager.prepare("a--b/c")

    asyncio.run(collide())
    # The archived repository keeps its own file, untouched by the refusal.
    assert (tmp_path / "models" / "a--b--c" / "f").read_bytes() == b"x"


def test_the_same_repository_is_already_archived_never_a_second_directory(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    again = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, again)

    async def readd() -> None:
        prepared = await manager.prepare("org/model")
        assert prepared.already_archived is True
        with pytest.raises(AlreadyArchived):
            await manager.start("org/model")

    asyncio.run(readd())
    assert again.download_log == []
    directories = [entry.name for entry in (tmp_path / "models").iterdir()]
    assert directories == ["org--model"]


def test_one_job_per_repository_at_a_time(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(files={FILE_A: b"a" * 64}, gate_file=FILE_A, gate=gate)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        with pytest.raises(JobAlreadyRunning):
            await manager.start("org/model")
        await manager.cancel("org/model")
        gate.set()
        await run_to_completion(manager)

    asyncio.run(run())
    assert client.download_log == [FILE_A]


def test_the_gate_refuses_a_file_the_client_did_not_really_write(tmp_path: Path) -> None:
    def short_writer(path: Path) -> None:
        path.write_bytes(b"too short")

    client = FakeHubClient(
        files={FILE_A: b"a" * 40, FILE_B: b"b" * 40}, writers={FILE_A: short_writer}
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert "gate" in (state.error or "") and FILE_A in (state.error or "")
    assert read_manifest(tmp_path / "models" / "org--model") is None
    (summary,) = scan_library(tmp_path / "models", tmp_path / "config").models
    assert summary.state == "incomplete"


def test_the_gate_refuses_a_symlink_planted_as_a_model_file(tmp_path: Path) -> None:
    def symlink_writer(path: Path) -> None:
        target = path.parent / "elsewhere.bin"
        target.write_bytes(b"b" * 40)
        path.symlink_to(target)

    client = FakeHubClient(files={FILE_A: b"a" * 40}, writers={FILE_A: symlink_writer})
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert "symlink" in (state.error or "")
    assert read_manifest(tmp_path / "models" / "org--model") is None


def test_job_view_reports_live_progress(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(
        files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
    )
    manager = make_manager(tmp_path, client)

    async def run() -> JobView | None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_B)
        view = manager.job_view("org/model")
        gate.set()
        await manager.cancel("org/model")
        await run_to_completion(manager)
        return view

    view = asyncio.run(run())

    assert isinstance(view, JobView)
    assert view.running is True
    assert view.status == "in_progress"
    assert view.current_file == FILE_B
    assert 0 < view.current_file_bytes <= 64
    assert view.files_total == 2
    # File one has left the download, and is recorded as done a moment later,
    # once its hash is in: both may be seen while file two is still arriving.
    assert view.files_done in (0, 1)
    assert view.files_done == sum(1 for file in view.files if file.status == "done")
    assert view.bytes_done == 40 * view.files_done + view.current_file_bytes


def test_the_view_without_a_state_file_says_the_revision_is_unknown(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(
        files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
    )
    manager = make_manager(tmp_path, client)

    async def run() -> JobView | None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_B)
        # The state file is gone while the task still runs: the fields that
        # come from it read as unknown.
        state_path(manager.settings.config_dir, "org/model").unlink()
        view = manager.job_view("org/model")
        gate.set()
        await run_to_completion(manager)
        return view

    view = asyncio.run(run())

    assert isinstance(view, JobView)
    assert view.running is True
    assert view.requested_revision is None
    assert view.revision is None
    assert view.is_update is False
    assert view.selected_files == []


def test_shutdown_cancels_a_running_job_and_persists_it(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(
        files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_B, gate=gate
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_B)
        stopping = asyncio.create_task(manager.shutdown())
        await asyncio.sleep(0)
        gate.set()  # the download proceeds into the tick where cancel is noticed
        await stopping

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "cancelled"
    assert read_manifest(tmp_path / "models" / "org--model") is None


def test_resume_all_drops_stale_state_of_a_complete_model(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())
    # Simulate the crash between writing the manifest and removing the state.
    state = state_on_disk(manager)
    assert state is None
    from hugging_raid.jobs.state import new_job_state, write_job_state

    stale = new_job_state(
        repo_id="org/model",
        requested_revision="main",
        revision="3" * 40,
        upstream=[],
        hub=HubBlock(),
    )
    write_job_state(tmp_path / "config", stale)
    fresh = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, fresh)

    async def resume() -> None:
        assert await manager.resume_all() == 0

    asyncio.run(resume())
    assert state_on_disk(manager) is None
    assert fresh.download_log == []


def test_prepare_describes_without_touching_disk(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES, sha="7" * 40)
    manager = make_manager(tmp_path, client)

    async def run() -> PrepareResult:
        return await manager.prepare("org/model")

    result = asyncio.run(run())

    assert result.already_archived is False
    assert result.description.repo_id == "org/model"
    assert result.description.sha == "7" * 40
    assert [(f.path, f.size) for f in result.description.files] == [(FILE_A, 40), (FILE_B, 40)]
    assert client.download_log == []
    assert not (tmp_path / "models").exists()
    assert state_on_disk(manager) is None


def test_nested_paths_are_archived_at_their_relative_path(tmp_path: Path) -> None:
    client = FakeHubClient(files={"nested/deep/weights.bin": b"w" * 20})
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    model_dir = tmp_path / "models" / "org--model"
    manifest = read_manifest(model_dir)
    assert manifest is not None
    assert (model_dir / "nested" / "deep" / "weights.bin").read_bytes() == b"w" * 20


def test_a_bad_selection_is_refused(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        with pytest.raises(InvalidSelection, match="not in the repository"):
            await manager.start("org/model", selected_files=["nope.gguf"])
        with pytest.raises(InvalidSelection, match="no files"):
            await manager.start("org/model", selected_files=[])

    asyncio.run(run())
    assert not (tmp_path / "models" / "org--model").exists()


def test_a_symlinked_model_directory_is_never_touched(tmp_path: Path) -> None:
    elsewhere = tmp_path / "elsewhere"
    (elsewhere / "org--model").mkdir(parents=True)
    (tmp_path / "models").mkdir(parents=True)
    (tmp_path / "models" / "org--model").symlink_to(elsewhere / "org--model")
    client = FakeHubClient(files=TWO_FILES)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        with pytest.raises(JobError, match="symlink"):
            await manager.start("org/model")

    asyncio.run(run())
    assert client.download_log == []
    assert (tmp_path / "models" / "org--model").is_symlink()


def test_the_manifest_is_written_after_every_file_passes(tmp_path: Path) -> None:
    """A library call returning is not proof (D5): the manifest follows the gate only."""
    client = FakeHubClient(files={FILE_A: b"a" * 40, FILE_B: b"b" * 40}, kill_on=FILE_B)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        with pytest.raises(ProcessKilled):
            await asyncio.wait_for(manager._tasks["org/model"], timeout=10)

    asyncio.run(run())
    model_dir = tmp_path / "models" / "org--model"
    assert (model_dir / FILE_A).exists()
    assert not manifest_path(model_dir).exists()


def test_the_real_client_factory_builds_the_real_client_offline(tmp_path: Path) -> None:
    """The lazy seam reaches the other agent's client without importing the library."""
    from hugging_raid.jobs.worker import real_client_factory

    client = real_client_factory(tmp_path / "hf")()

    assert type(client).__name__ == "RealHubClient"


# -- Parallel downloads (``download_workers``, MILESTONES.md D5, amended) --------

#: Sixteen chunks each at the 20 ms these tests use: 320 ms per file, so a lane
#: cannot run through its file before the others have started, even on a loaded
#: CI runner (an 80 ms file did, 2026-12-11).
SIX_FILES = {f"model-{i:05d}.safetensors": bytes([i]) * 256 for i in range(1, 7)}


class CountingHub(FakeHubClient):
    """The fake Hub, counting how many downloads are in flight at once."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._count_lock = threading.Lock()
        self.in_flight = 0
        self.peak_in_flight = 0

    def download(
        self,
        repo_id: str,
        sha: str,
        filename: str,
        local_dir: Path,
        on_progress: Any = None,
    ) -> Path:
        with self._count_lock:
            self.in_flight += 1
            self.peak_in_flight = max(self.peak_in_flight, self.in_flight)
        try:
            return super().download(repo_id, sha, filename, local_dir, on_progress)
        finally:
            with self._count_lock:
                self.in_flight -= 1


class DeafCountingHub(CountingHub):
    """A Hub whose abort stops nothing, as one without hf_xet."""

    def abort_downloads(self) -> None:
        pass


def test_four_files_download_at_once_by_default(tmp_path: Path) -> None:
    client = CountingHub(files=SIX_FILES, chunk_delay=0.02)
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.peak_in_flight == 4
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None and len(manifest.files) == 6
    assert {f.sha256 for f in manifest.files} == {sha256_of(data) for data in SIX_FILES.values()}


@pytest.mark.parametrize("workers", [1, 2])
def test_the_setting_caps_the_files_in_flight(tmp_path: Path, workers: int) -> None:
    client = CountingHub(files=SIX_FILES, chunk_delay=0.02)
    manager = make_manager(tmp_path, client, workers=workers)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.peak_in_flight == workers
    assert read_manifest(tmp_path / "models" / "org--model") is not None


def test_one_failed_file_starts_no_more_and_keeps_the_files_in_flight(tmp_path: Path) -> None:
    """As the Hub's own ``hf download``: the lanes in flight finish, nothing new starts."""
    names = list(SIX_FILES)
    first, rest = names[0], names[1:]
    client = CountingHub(
        files=SIX_FILES,
        chunk_delay=0.02,
        download_failures={first: [AccessDenied("gated")]},
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    model_dir = tmp_path / "models" / "org--model"
    assert client.download_log == names[:4], "the four lanes started; no fifth file did"
    for name in rest[:3]:
        assert (model_dir / name).stat().st_size == len(SIX_FILES[name]), (
            f"{name} was in flight and finished"
        )
    assert not (model_dir / names[4]).exists()
    assert read_manifest(model_dir) is None
    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert first in (state.error or "")
    assert sum(1 for entry in state.selected_files if entry.status == "done") == 3


def test_the_live_view_says_which_files_are_in_flight_and_how_far_they_are(
    tmp_path: Path,
) -> None:
    """A file is `pending` until it has wholly arrived: the view says more."""
    third = "model-00003.safetensors"
    gate = threading.Event()
    client = FakeHubClient(
        files={FILE_A: b"a" * 64, FILE_B: b"b" * 40, third: b"c" * 32},
        gate_file=FILE_A,
        gate=gate,
    )
    manager = make_manager(tmp_path, client, workers=2)

    async def run() -> list[JobFile]:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_A)
        view = manager.job_view("org/model")
        assert view is not None
        files = view.files
        # Let the held download finish, or the test waits out the gate's timeout.
        gate.set()
        await run_to_completion(manager)
        return files

    by_path = {file.path: file for file in asyncio.run(run())}

    assert by_path[FILE_A].in_flight is True, "the file being downloaded"
    assert 0 < by_path[FILE_A].received <= 16
    assert by_path[FILE_A].status == "pending", "the persisted word waits for the whole file"
    # File two started beside file one and is tiny, with nothing to slow it:
    # by now it is arriving, verifying or done, and which one is a matter of
    # timing. So hold every file to the rule instead of to one moment: the
    # bytes received agree with whether it is in flight and with its status.
    for file in by_path.values():
        if file.in_flight:
            assert file.status == "pending", file
            assert 0 <= file.received <= file.expected_size, file
        elif file.status in ("downloaded", "done"):
            assert file.received == file.expected_size, file
        else:
            assert file.status == "pending" and file.received == 0, file
    # File two has started (two lanes, and it is second), so it is not untouched.
    file_b = by_path[FILE_B]
    assert file_b.in_flight or file_b.status != "pending" or file_b.received > 0
    assert by_path[third].in_flight is False and by_path[third].received == 0, "not started"


def test_the_live_view_counts_the_bytes_of_every_file_in_flight(tmp_path: Path) -> None:
    gate = threading.Event()
    client = FakeHubClient(
        files={FILE_A: b"a" * 40, FILE_B: b"b" * 64}, gate_file=FILE_A, gate=gate, chunk_delay=0.01
    )
    manager = make_manager(tmp_path, client)

    async def run() -> JobView:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_A)
        while True:
            view = manager.job_view("org/model")
            assert view is not None
            if view.bytes_done > view.current_file_bytes:
                break  # file two has reported bytes of its own
            await asyncio.sleep(0)
        gate.set()
        await manager.cancel("org/model")
        await run_to_completion(manager)
        return view

    view = asyncio.run(run())

    assert view.current_file == FILE_A, "the first file in selection order is named"
    assert view.current_file_total == 40
    assert view.current_file_bytes <= 40
    assert view.bytes_done > view.current_file_bytes, "file two's bytes are counted as well"
    # ...each of them once: file two's 64 bytes at most, and nothing counted twice.
    assert view.bytes_done <= view.current_file_bytes + 64


# -- A pause stops the file in flight (measured against the real Hub, 2026-12-09)


def test_a_pause_stops_a_file_that_does_not_hear_the_progress_hook(tmp_path: Path) -> None:
    """The Xet path swallows an exception raised from the hook: the abort ends it."""
    client = FakeHubClient(
        files={FILE_A: b"a" * 64, FILE_B: b"b" * 64}, chunk_delay=0.02, deaf={FILE_A}
    )
    manager = make_manager(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_A)
        assert await manager.cancel("org/model") == "cancelling"
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.abort_calls == 1
    state = state_on_disk(manager)
    assert state is not None and state.status == "cancelled"
    assert read_manifest(tmp_path / "models" / "org--model") is None
    partial = tmp_path / "models" / "org--model" / FILE_A
    assert partial.exists()
    assert partial.stat().st_size < 64, "the file stopped mid-transfer, not at its end"


def test_a_pause_lands_between_two_files_when_the_hook_is_not_heard(tmp_path: Path) -> None:
    """Without any abort reaching it, the next file is still never started."""
    client = DeafCountingHub(files=SIX_FILES, chunk_delay=0.02, deaf=set(SIX_FILES))
    manager = make_manager(tmp_path, client, workers=1)

    async def run() -> None:
        await manager.start("org/model")
        await until_mid_file(manager, next(iter(SIX_FILES)))
        await manager.cancel("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "cancelled"
    # The file that was in flight ran to its end (the hook is not heard), and
    # that was the last one.
    assert client.download_log == list(SIX_FILES)[:1]
