"""The job worker's corner cases: collisions, secrets, cancel paths, resume.

Everything here drives a ``JobManager`` with the scripted fake Hub, an instant
sleeper and a fake disk (``tests/fixtures/fake_hub.py``), offline and fast.
Where a test names a defect in a comment, it is the repro for the fix agent:
the assertion states the decided behaviour, not what the code does today.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import threading
from pathlib import Path
from typing import Any

import pytest

from hugging_raid.archive.manifest import HubBlock, UpstreamFile, read_manifest
from hugging_raid.archive.paths import InvalidRepoId
from hugging_raid.hub.contract import (
    AccessDenied,
    HubClient,
    HubSearchResult,
    HubUpstream,
    ProgressCallback,
    RateLimited,
    RepositoryDescription,
)
from hugging_raid.hub.contract import UpstreamFile as ContractUpstreamFile
from hugging_raid.jobs.state import (
    HashCacheEntry,
    new_job_state,
    read_job_state,
    state_path,
    write_job_state,
)
from hugging_raid.jobs.worker import (
    BACKOFF_SECONDS,
    DirectoryCollision,
    JobCancelled,
    JobManager,
    NotEnoughSpace,
)
from tests.fixtures.fake_hub import (
    FakeHubClient,
    InstantSleeper,
    ProcessKilled,
    fake_disk_usage,
)
from tests.test_worker import (
    FILE_A,
    FILE_B,
    TWO_FILES,
    make_settings,
    run_to_completion,
    sha256_of,
    state_on_disk,
    until_mid_file,
)

FREE = 10**12


def manager_with(
    tmp_path: Path,
    client: HubClient,
    sleeper: InstantSleeper | None = None,
    *,
    free: int = FREE,
) -> JobManager:
    """A manager around any HubClient (the fake or a router of fakes)."""
    return JobManager(
        make_settings(tmp_path),
        lambda: client,
        sleeper=sleeper if sleeper is not None else InstantSleeper(),
        disk_usage=fake_disk_usage(free),
    )


class MultiRepoHub:
    """One fake per repository id, routed by id: several repositories, one Hub."""

    def __init__(self, clients: dict[str, FakeHubClient]) -> None:
        self.repos = clients

    def describe(self, repo_id: str, revision: str = "main") -> RepositoryDescription:
        return self.repos[repo_id].describe(repo_id, revision)

    def download(
        self,
        repo_id: str,
        sha: str,
        filename: str,
        local_dir: Path,
        on_progress: ProgressCallback | None = None,
    ) -> Path:
        return self.repos[repo_id].download(repo_id, sha, filename, local_dir, on_progress)

    def abort_downloads(self) -> None:
        """Like the real one: the abort is shared by the whole process."""
        for client in self.repos.values():
            client.abort_downloads()

    def search(self, query: str, limit: int) -> list[HubSearchResult]:
        """The first repository's scripted answer; these tests never search."""
        return next(iter(self.repos.values())).search(query, limit)

    def upstream_of(self, repo_id: str, revision: str) -> HubUpstream:
        """The routed repository's answer; these tests never check for updates."""
        return self.repos[repo_id].upstream_of(repo_id, revision)


class AdvertisedSizesHub(FakeHubClient):
    """Sizes the Hub reports that differ from the bytes the fake serves (D6)."""

    def __init__(self, files: dict[str, bytes], advertised: dict[str, int]) -> None:
        super().__init__(files=files)
        self._advertised = advertised

    def describe(self, repo_id: str, revision: str = "main") -> RepositoryDescription:
        base = super().describe(repo_id, revision)
        return RepositoryDescription(
            repo_id=base.repo_id,
            requested_revision=base.requested_revision,
            sha=base.sha,
            files=[
                ContractUpstreamFile(path=file.path, size=self._advertised[file.path])
                for file in base.files
            ],
            hub=base.hub,
            details=base.details,
        )


class CancellingHub(FakeHubClient):
    """D4: a client that aborts with JobCancelled itself, outside the hook."""

    def __init__(self, cancel_on: str, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self._cancel_on = cancel_on

    def download(
        self,
        repo_id: str,
        sha: str,
        filename: str,
        local_dir: Path,
        on_progress: ProgressCallback | None = None,
    ) -> Path:
        if filename == self._cancel_on:
            raise JobCancelled(repo_id)
        return super().download(repo_id, sha, filename, local_dir, on_progress)


# -- D1: a directory-name collision is refused, whatever is on the disk ---------


def test_a_running_job_for_the_same_directory_name_is_a_collision(tmp_path: Path) -> None:
    # "a/b--c" and "a--b/c" share the directory name "a--b--c" (and the job
    # state file named after it): while a job for one of them is running, a
    # start for the other is refused as a DirectoryCollision, not as a
    # JobAlreadyRunning, which is reserved for the same repository.
    gate = threading.Event()
    running = FakeHubClient(repo_id="a/b--c", files={"f": b"x" * 64}, gate_file="f", gate=gate)
    other = FakeHubClient(repo_id="a--b/c", files={"f": b"y"})
    manager = manager_with(tmp_path, MultiRepoHub({"a/b--c": running, "a--b/c": other}))

    async def scenario() -> None:
        await manager.start("a/b--c")
        await until_mid_file(manager, "f", "a/b--c")
        try:
            with pytest.raises(DirectoryCollision, match="a--b--c"):
                await manager.start("a--b/c")
        finally:
            # Release the gated download even when the refusal above fails, so
            # the test tears down without waiting out the fake's 30 s timeout.
            await manager.cancel("a/b--c")
            gate.set()
            await run_to_completion(manager, "a/b--c")

    asyncio.run(scenario())
    assert other.download_log == [], "the colliding repository must not download a byte"


def test_a_crashed_job_state_for_the_same_directory_name_is_a_collision(tmp_path: Path) -> None:
    # A job for "a/b--c" crashed and left an in_progress state at a--b--c.json:
    # starting "a--b/c" is a collision whatever the state's status, because the
    # state file belongs to another repository.
    state = new_job_state(
        repo_id="a/b--c",
        requested_revision="main",
        revision="0" * 40,
        upstream=[UpstreamFile(path="f", size=1)],
        hub=HubBlock(),
    )
    write_job_state(tmp_path / "config", state)
    (tmp_path / "models" / "a--b--c").mkdir(parents=True)
    other = FakeHubClient(repo_id="a--b/c", files={"f": b"y"})
    manager = manager_with(tmp_path, other)

    async def scenario() -> None:
        with pytest.raises(DirectoryCollision, match="a--b--c"):
            await manager.start("a--b/c")

    asyncio.run(scenario())
    assert other.download_log == []


def test_a_state_file_that_says_cancelled_reads_as_paused(tmp_path: Path) -> None:
    # Before the rename a paused job was written as "cancelled". It is the
    # same thing, so it reads as paused and is written back as paused.
    config = tmp_path / "config"
    state = new_job_state(
        repo_id="org/model",
        requested_revision="main",
        revision="0" * 40,
        upstream=[UpstreamFile(path="f", size=1)],
        hub=HubBlock(),
    )
    path = write_job_state(config, state)
    path.write_text(path.read_text(encoding="utf-8").replace("in_progress", "cancelled"))

    read = read_job_state(path)
    assert read is not None and read.status == "paused"
    write_job_state(config, read)
    assert "cancelled" not in path.read_text(encoding="utf-8")


def test_a_failed_job_state_of_another_repository_is_a_collision(tmp_path: Path) -> None:
    # The state file a--b--c.json belongs to "a/b--c" and says failed: a job
    # state of another repository blocks the start whatever its status, so
    # starting "a--b/c" is refused as a collision.
    first = FakeHubClient(
        repo_id="a/b--c",
        files={"f": b"x", "g": b"z"},
        download_failures={"g": [AccessDenied("this token cannot read g")]},
    )
    manager = manager_with(tmp_path, first)

    async def fail_it() -> None:
        await manager.start("a/b--c")
        await run_to_completion(manager, "a/b--c")

    asyncio.run(fail_it())
    state = read_job_state(state_path(tmp_path / "config", "a/b--c"))
    assert state is not None and state.status == "failed"

    other = FakeHubClient(repo_id="a--b/c", files={"f": b"y"})
    manager = manager_with(tmp_path, other)

    async def collide() -> None:
        with pytest.raises(DirectoryCollision, match="a--b--c"):
            await manager.start("a--b/c")

    asyncio.run(collide())
    assert other.download_log == []
    assert read_manifest(tmp_path / "models" / "a--b--c") is None


def test_a_completed_archive_holds_its_own_repository_bytes(tmp_path: Path) -> None:
    # A completed archive holds its own repository bytes because the colliding
    # start is refused before anything is touched: "a--b/c" never downloads,
    # never completes an archive over "a/b--c"'s leftovers, and the failed
    # job's hash cache is never carried across repositories.
    first = FakeHubClient(
        repo_id="a/b--c",
        files={"f": b"x", "g": b"z"},
        download_failures={"g": [AccessDenied("this token cannot read g")]},
    )
    manager = manager_with(tmp_path, first)

    async def fail_it() -> None:
        await manager.start("a/b--c")
        await run_to_completion(manager, "a/b--c")

    asyncio.run(fail_it())

    other = FakeHubClient(repo_id="a--b/c", files={"f": b"y"})
    manager = manager_with(tmp_path, other)

    async def collide() -> None:
        with contextlib.suppress(DirectoryCollision):
            await manager.start("a--b/c")
            await run_to_completion(manager, "a--b/c")

    asyncio.run(collide())
    on_disk = (tmp_path / "models" / "a--b--c" / "f").read_bytes()
    assert on_disk == b"x", "the refusal leaves the other job's leftover untouched"
    assert other.download_log == []
    assert read_manifest(tmp_path / "models" / "a--b--c") is None


# -- D3: no secret ever reaches a job state -------------------------------------


def test_a_hub_error_message_never_carries_a_token_into_the_job_state(tmp_path: Path) -> None:
    # AGENTS.md rule 5: the worker redacts error text at the single point it is
    # persisted (state.error), so a token the Hub echoed in its message never
    # reaches the job state under /config/jobs, while the failure is still
    # explained there.
    token = "hf_" + "1a2b3c4d5e6f" * 3  # token-shaped, fake, no underscore inside
    poisoned = AccessDenied(f"the Hub rejected the token {token} for org/model")
    client = FakeHubClient(files=TWO_FILES, download_failures={FILE_A: [poisoned]})
    manager = manager_with(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert state.error is not None, "the failure is still explained, just without the secret"
    raw = state_path(manager.settings.config_dir, "org/model").read_text(encoding="utf-8")
    assert token not in raw, "the token shape reached the job state on disk"


# -- D4: a client that cancels by exception -------------------------------------


def test_a_client_raising_job_cancelled_directly_ends_the_job_as_cancelled(tmp_path: Path) -> None:
    client = CancellingHub(cancel_on=FILE_A, files=TWO_FILES)
    manager = manager_with(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "paused"
    assert read_manifest(tmp_path / "models" / "org--model") is None
    # File two downloads beside file one (``download_workers``); it is stopped
    # by the same cancel, and nothing is fetched a second time.
    assert client.download_log.count(FILE_A) == 0
    assert client.download_log.count(FILE_B) <= 1


# -- D6: the space check counts the selection -----------------------------------


def test_the_space_check_counts_the_selection_not_the_repository(tmp_path: Path) -> None:
    one_tebibyte = 1024**4
    client = AdvertisedSizesHub(
        files={"small.bin": b"s" * 10, "huge.bin": b"h" * 10},
        advertised={"small.bin": 10, "huge.bin": one_tebibyte},
    )
    manager = manager_with(tmp_path, client, free=2 * 1024**3)

    async def run() -> None:
        with pytest.raises(NotEnoughSpace, match="not enough space"):
            await manager.start("org/model")  # the whole 1 TiB repository does not fit
        await manager.start("org/model", selected_files=["small.bin"])
        await run_to_completion(manager)

    asyncio.run(run())

    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    assert manifest.total_size == 10, "only the selection is counted, never the repository"


# -- (a) resume-complete: the crash window before step 9 -------------------------


def test_resume_all_finishes_a_fully_downloaded_job_without_any_download(tmp_path: Path) -> None:
    model_dir = tmp_path / "models" / "org--model"
    model_dir.mkdir(parents=True)
    for name, data in TWO_FILES.items():
        (model_dir / name).write_bytes(data)
    state = new_job_state(
        repo_id="org/model",
        requested_revision="main",
        revision="0" * 40,
        upstream=[UpstreamFile(path=name, size=len(data)) for name, data in TWO_FILES.items()],
        hub=HubBlock(license="mit"),
    )
    for entry in state.selected_files:
        entry.status = "done"
    state.hashes = {
        name: HashCacheEntry(
            size=len(data),
            mtime_ns=(model_dir / name).stat().st_mtime_ns,
            sha256=sha256_of(data),
        )
        for name, data in TWO_FILES.items()
    }
    write_job_state(tmp_path / "config", state)

    fresh = FakeHubClient(files=TWO_FILES)
    manager = manager_with(tmp_path, fresh)

    async def run() -> None:
        assert await manager.resume_all() == 1
        await run_to_completion(manager)

    asyncio.run(run())

    assert fresh.download_log == [], "nothing may be fetched: every file is done and cached"
    assert fresh.describe_log == [], "resume asks the Hub for nothing"
    manifest = read_manifest(model_dir)
    assert manifest is not None
    assert [(f.path, f.size, f.sha256) for f in manifest.files] == [
        (name, len(data), sha256_of(data)) for name, data in TWO_FILES.items()
    ]
    assert manifest.hub.license == "mit"
    assert state_on_disk(manager) is None, "the state is removed once the manifest exists"


# -- (b) retry counting -----------------------------------------------------------


def test_rate_limited_four_times_succeeds_on_the_fifth_attempt(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES, download_failures={FILE_A: [RateLimited("slow")] * 4})
    sleeper = InstantSleeper()
    manager = manager_with(tmp_path, client, sleeper)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert client.attempts(FILE_A) == 5
    assert sleeper.slept == list(BACKOFF_SECONDS)
    assert read_manifest(tmp_path / "models" / "org--model") is not None


def test_rate_limited_five_times_fails_naming_the_attempt_count(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES, download_failures={FILE_A: [RateLimited("slow")] * 5})
    manager = manager_with(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert "after 5 attempt(s)" in (state.error or "")
    assert read_manifest(tmp_path / "models" / "org--model") is None


def test_a_401_after_a_finished_file_fails_fast_and_the_file_survives_for_resume(
    tmp_path: Path,
) -> None:
    first = FakeHubClient(
        files=TWO_FILES, download_failures={FILE_B: [AccessDenied("this token cannot read b")]}
    )
    sleeper = InstantSleeper()
    manager = manager_with(tmp_path, first, sleeper)

    async def run() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(run())

    assert first.attempts(FILE_B) == 1, "401 is never retried"
    assert sleeper.slept == []
    state = state_on_disk(manager)
    assert state is not None and state.status == "failed"
    assert [entry.path for entry in state.selected_files if entry.status == "done"] == [FILE_A]
    assert (tmp_path / "models" / "org--model" / FILE_A).exists()

    second = FakeHubClient(files={FILE_A: b"z" * 40, FILE_B: b"b" * 40})
    manager = manager_with(tmp_path, second)

    async def resume() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(resume())

    assert second.download_log == [FILE_B], "the finished file is not fetched again"
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    carried = next(f for f in manifest.files if f.path == FILE_A)
    assert carried.sha256 == sha256_of(TWO_FILES[FILE_A]), "the carried hash survives the resume"


# -- (c) cancel during the first file ---------------------------------------------


def test_cancel_during_the_first_file_leaves_it_partial_and_the_job_resumable(
    tmp_path: Path,
) -> None:
    gate = threading.Event()
    client = FakeHubClient(files=TWO_FILES, gate_file=FILE_A, gate=gate)
    manager = manager_with(tmp_path, client)

    async def run() -> None:
        await manager.start("org/model")
        await until_mid_file(manager, FILE_A)
        assert await manager.cancel("org/model") == "cancelling"
        gate.set()
        await run_to_completion(manager)

    asyncio.run(run())

    model_dir = tmp_path / "models" / "org--model"
    state = state_on_disk(manager)
    assert state is not None and state.status == "paused"
    assert read_manifest(model_dir) is None
    partial = model_dir / FILE_A
    assert partial.exists()
    assert 0 < partial.stat().st_size < len(TWO_FILES[FILE_A]), "file one stopped mid-transfer"

    fresh = FakeHubClient(files=TWO_FILES)
    manager = manager_with(tmp_path, fresh)

    async def resume() -> None:
        await manager.start("org/model")
        await run_to_completion(manager)

    asyncio.run(resume())

    # File one was interrupted, so it is fetched again. File two downloads
    # beside it (``download_workers``): fetched again if the cancel caught it
    # too, kept if it had already finished.
    assert fresh.download_log in ([FILE_A], [FILE_A, FILE_B])
    assert read_manifest(model_dir) is not None


# -- (d) gate strictness: a replaced file with a faked mtime ----------------------


def test_a_replaced_file_with_a_faked_mtime_keeps_the_cached_hash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Ruling of 2026-11-25: the size+mtime cache is the design; its tension with D4 is accepted.
    import hugging_raid.jobs.worker as worker_module

    hashed: list[str] = []
    real_hash = worker_module._sha256_file

    def counting_hash(path: Path) -> str:
        hashed.append(path.name)
        return real_hash(path)

    monkeypatch.setattr(worker_module, "_sha256_file", counting_hash)

    killed = FakeHubClient(files=TWO_FILES, kill_on=FILE_B)
    manager = manager_with(tmp_path, killed)

    async def first_run() -> None:
        await manager.start("org/model")
        with pytest.raises(ProcessKilled):
            await asyncio.wait_for(manager._tasks["org/model"], timeout=10)

    asyncio.run(first_run())

    target = tmp_path / "models" / "org--model" / FILE_A
    mtime_ns = target.stat().st_mtime_ns
    target.write_bytes(b"z" * 40)  # same size, different bytes
    os.utime(target, ns=(mtime_ns, mtime_ns))  # the cache still looks valid

    fresh = FakeHubClient(files=TWO_FILES)
    manager = manager_with(tmp_path, fresh)

    async def second_run() -> None:
        await manager.resume_all()
        await run_to_completion(manager)

    asyncio.run(second_run())

    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    recorded = next(f for f in manifest.files if f.path == FILE_A).sha256
    assert recorded == sha256_of(TWO_FILES[FILE_A]), (
        "the cached hash is trusted when size and mtime match, even though the "
        "bytes on disk were replaced"
    )
    assert hashed == [FILE_A, FILE_B], (
        "FILE_A is hashed once, before the crash; the resume hashes only FILE_B"
    )


# -- (e) the resumed manifest keeps the original listing and hub -------------------


def test_a_resumed_job_writes_the_original_listing_and_prepare_time_hub(
    tmp_path: Path,
) -> None:
    listing = {"a.safetensors": b"a" * 10, "b.safetensors": b"b" * 10, "c.gguf": b"c" * 10}
    captured = HubBlock(license="apache-2.0", tags=["prepare-time"])
    first = FakeHubClient(files=listing, hub=captured, kill_on="b.safetensors")
    manager = manager_with(tmp_path, first)

    async def first_run() -> None:
        await manager.start("org/model")
        with pytest.raises(ProcessKilled):
            await asyncio.wait_for(manager._tasks["org/model"], timeout=10)

    asyncio.run(first_run())

    second = FakeHubClient(files=listing, hub=HubBlock(license="wrong"))
    manager = manager_with(tmp_path, second)

    async def second_run() -> None:
        assert await manager.resume_all() == 1
        await run_to_completion(manager)

    asyncio.run(second_run())

    assert second.describe_log == [], "resume makes no second describe call"
    manifest = read_manifest(tmp_path / "models" / "org--model")
    assert manifest is not None
    assert [f.path for f in manifest.upstream_files] == list(listing)
    assert manifest.hub == captured, "the hub block is the one captured at prepare time"


# -- (f) concurrency ----------------------------------------------------------------


def test_two_repositories_archive_in_parallel_without_sharing_state(tmp_path: Path) -> None:
    gate_one, gate_two = threading.Event(), threading.Event()
    one = FakeHubClient(repo_id="org/one", files={"f1": b"1" * 64}, gate_file="f1", gate=gate_one)
    two = FakeHubClient(repo_id="org/two", files={"f2": b"2" * 64}, gate_file="f2", gate=gate_two)
    manager = manager_with(tmp_path, MultiRepoHub({"org/one": one, "org/two": two}))

    async def run() -> None:
        await manager.start("org/one")
        await manager.start("org/two")
        await until_mid_file(manager, "f1", "org/one")
        await until_mid_file(manager, "f2", "org/two")
        assert manager.is_running("org/one") and manager.is_running("org/two")
        task_one, task_two = manager._tasks["org/one"], manager._tasks["org/two"]
        gate_one.set()
        gate_two.set()
        await asyncio.wait_for(asyncio.gather(task_one, task_two), timeout=10)

    asyncio.run(run())

    assert (tmp_path / "models" / "org--one" / "f1").read_bytes() == b"1" * 64
    assert (tmp_path / "models" / "org--two" / "f2").read_bytes() == b"2" * 64
    assert read_manifest(tmp_path / "models" / "org--one") is not None
    assert read_manifest(tmp_path / "models" / "org--two") is not None
    assert not (tmp_path / "config" / "jobs" / "org--one.json").exists()
    assert not (tmp_path / "config" / "jobs" / "org--two.json").exists()


def test_an_invalid_repo_id_is_still_rejected_by_the_manager(tmp_path: Path) -> None:
    client = FakeHubClient(files=TWO_FILES)
    manager = manager_with(tmp_path, client)

    async def run() -> None:
        with pytest.raises(InvalidRepoId):
            await manager.start("org//model")

    asyncio.run(run())
    assert client.describe_log == []


def test_the_pause_of_one_job_does_not_fail_another(tmp_path: Path) -> None:
    """The abort stops every transfer in the process; the other job fetches again.

    Measured against the real Hub (2026-12-09): the Xet session is shared, and
    its abort is the only thing that stops a file the progress hook cannot.
    """
    # 320 ms per file: job one's file must still be arriving when job two is.
    one = FakeHubClient(repo_id="org/one", files={"f1": b"1" * 256}, chunk_delay=0.02, deaf={"f1"})
    two = FakeHubClient(repo_id="org/two", files={"f2": b"2" * 256}, chunk_delay=0.02, deaf={"f2"})
    manager = manager_with(tmp_path, MultiRepoHub({"org/one": one, "org/two": two}))

    async def run() -> None:
        await manager.start("org/one")
        await manager.start("org/two")
        await until_mid_file(manager, "f1", "org/one")
        await until_mid_file(manager, "f2", "org/two")
        await manager.cancel("org/one")
        await run_to_completion(manager, "org/one")
        await run_to_completion(manager, "org/two")

    asyncio.run(run())

    assert one.abort_calls == 1 and two.abort_calls == 1
    stopped = read_job_state(state_path(manager.settings.config_dir, "org/one"))
    assert stopped is not None and stopped.status == "paused"
    assert two.download_log == ["f2", "f2"], "the other job fetched its file again"
    manifest = read_manifest(tmp_path / "models" / "org--two")
    assert manifest is not None and manifest.repo_id == "org/two"
