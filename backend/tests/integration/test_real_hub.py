"""The real Hub, the real library, the real worker: once, opt-in, tiny.

MILESTONES.md section 7 names the three shapes and the repositories confirmed
for them. Everything here downloads under 2 MB in total and runs only with
``HFRAID_INTEGRATION=1``; the ordinary suite never selects these tests.

What only this file can prove:

* the contract's translation of real Hub answers (a real sha, real sizes);
* a real ``hf_hub_download`` into a real ``local_dir``, with the library's
  ``.cache/huggingface`` metadata landing inside it (D13);
* the worker driving the real client end to end, from describe to manifest;
* the classifier against the real metadata of the diffusers-shaped repository
  (the §4 row "confirm each against real repositories in M1");
* how big the library's Xet scratch under ``HF_HOME`` gets (section 8: measure
  it in M1).
"""

from __future__ import annotations

import asyncio
import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest

from hugging_raid.archive.manifest import read_manifest
from hugging_raid.classify.classifier import classify
from hugging_raid.hub.client import RealHubClient
from hugging_raid.hub.contract import HubError
from hugging_raid.jobs.worker import JobManager, real_client_factory
from hugging_raid.settings import Settings

pytestmark = pytest.mark.integration

SAFETENSORS_REPO = "hf-internal-testing/tiny-random-Bert-safetensors"
SAFETENSORS_FILE = "model.safetensors"
SAFETENSORS_SIZE = 524_633

GGUF_REPO = "ggml-org/models"
GGUF_FILE = "tinyllamas/stories260K.gguf"
GGUF_SIZE = 1_185_376

DIFFUSERS_REPO = "hf-internal-testing/tiny-stable-diffusion-torch"
DIFFUSERS_FILE = "model_index.json"


@pytest.fixture
def sandbox(tmp_path: Path) -> Iterator[Settings]:
    """An isolated archive, config and HF_HOME, so nothing real is touched."""
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
    )
    settings.models_root.mkdir()
    settings.config_dir.mkdir()
    settings.hf_home.mkdir()
    yield settings
    shutil.rmtree(tmp_path, ignore_errors=True)


def test_describe_resolves_and_lists_the_real_repository(sandbox: Settings) -> None:
    client = RealHubClient(sandbox.hf_home)

    description = client.describe(SAFETENSORS_REPO)

    assert len(description.sha) == 40
    assert all(character in "0123456789abcdef" for character in description.sha)
    paths = {file.path: file.size for file in description.files}
    assert paths[SAFETENSORS_FILE] == SAFETENSORS_SIZE
    assert description.hub.gated is False


def test_a_real_download_writes_the_file_and_its_library_metadata(sandbox: Settings) -> None:
    client = RealHubClient(sandbox.hf_home)
    description = client.describe(SAFETENSORS_REPO)

    progress: list[tuple[int, int]] = []
    returned = client.download(
        SAFETENSORS_REPO,
        description.sha,
        SAFETENSORS_FILE,
        sandbox.models_root / "probe--dir",
        on_progress=lambda delta, total: progress.append((delta, total)),
    )

    assert Path(returned).stat().st_size == SAFETENSORS_SIZE
    assert (sandbox.models_root / "probe--dir" / SAFETENSORS_FILE).stat().st_size == (
        SAFETENSORS_SIZE
    )
    # D13: the library's own metadata lives inside the model directory, in a
    # dot-folder every scan ignores.
    cache = sandbox.models_root / "probe--dir" / ".cache" / "huggingface"
    assert cache.is_dir(), "the library's .cache/huggingface metadata is missing"
    # The progress hook saw the whole file.
    assert sum(delta for delta, _ in progress) >= SAFETENSORS_SIZE


def test_describe_refuses_an_unknown_repository_cleanly(sandbox: Settings) -> None:
    client = RealHubClient(sandbox.hf_home)

    with pytest.raises(HubError) as raised:
        client.describe("hf-internal-testing/no-such-repository-20261125")

    assert raised.value.status_code in (401, 404)
    assert not raised.value.retryable


async def _archive_to_completion(manager: JobManager, repo_id: str, selected: list[str]) -> None:
    """Start a job and see it through, in the one loop that owns its task."""
    await manager.start(repo_id, "main", selected_files=selected)
    others = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    await asyncio.gather(*others)


def test_the_worker_archives_a_real_gguf_selection_end_to_end(sandbox: Settings) -> None:
    manager = JobManager(sandbox, real_client_factory(sandbox.hf_home))

    asyncio.run(_archive_to_completion(manager, GGUF_REPO, [GGUF_FILE]))

    model_dir = sandbox.models_root / "ggml-org--models"
    manifest = read_manifest(model_dir)
    assert manifest is not None, "the job finished without writing a manifest"
    assert manifest.repo_id == GGUF_REPO
    assert manifest.files[0].path == GGUF_FILE
    assert manifest.files[0].size == GGUF_SIZE
    assert len(manifest.files[0].sha256) == 64
    assert manifest.total_size == GGUF_SIZE
    # The selection was partial: the repository holds 29 files.
    assert len(manifest.upstream_files) > 1
    assert (model_dir / GGUF_FILE).stat().st_size == GGUF_SIZE


def test_the_classifier_reads_a_real_diffusers_repository(sandbox: Settings) -> None:
    manager = JobManager(sandbox, real_client_factory(sandbox.hf_home))

    asyncio.run(_archive_to_completion(manager, DIFFUSERS_REPO, [DIFFUSERS_FILE]))

    model_dir = sandbox.models_root / "hf-internal-testing--tiny-stable-diffusion-torch"
    manifest = read_manifest(model_dir)
    assert manifest is not None

    def read_file(path: str) -> str | None:
        file = model_dir / path
        return file.read_text(encoding="utf-8") if file.is_file() else None

    result = classify(manifest, read_file)
    assert "diffusers" in result.runtime


def test_measure_the_xet_scratch_under_hf_home(sandbox: Settings) -> None:
    """Section 8: how big does the library's scratch under HF_HOME get?"""
    client = RealHubClient(sandbox.hf_home)
    description = client.describe(SAFETENSORS_REPO)
    client.download(
        SAFETENSORS_REPO, description.sha, SAFETENSORS_FILE, sandbox.models_root / "probe--dir"
    )

    def tree_size(path: Path) -> int:
        return sum(
            entry.stat().st_size
            for entry in path.rglob("*")
            if entry.is_file() and not entry.is_symlink()
        )

    total = tree_size(sandbox.hf_home)
    # Recorded in MILESTONES.md: a 0.5 MB download left a scratch of this size.
    # The bound is loose so the test says "small", not a number that must match.
    assert total < 50 * 1024 * 1024, f"HF_HOME grew to {total} bytes for a 0.5 MB file"
