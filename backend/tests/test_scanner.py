"""The scanner: the library is a directory scan, and manifests are the truth.

MILESTONES.md section 3 decides every case asserted here: complete needs a
readable manifest, in_progress needs a job state saying so, anything else is
incomplete; dot-directories are invisible (rule 9) and symlinks are skipped
and reported, never followed (rule 1). A truncated manifest counts as no
manifest, and an unreadable job state as no state.
"""

from __future__ import annotations

from pathlib import Path

from hugging_raid.archive.manifest import (
    ArchivedFile,
    HubBlock,
    Manifest,
    ToolBlock,
    UpstreamFile,
    manifest_path,
)
from hugging_raid.archive.paths import model_dir_name
from hugging_raid.archive.scanner import scan_library
from hugging_raid.jobs.state import new_job_state, write_job_state

SHA = "1" * 40


def make_manifest(
    *,
    repo_id: str = "org/model",
    files: list[tuple[str, int]] | None = None,
    upstream: list[tuple[str, int]] | None = None,
    hub: HubBlock | None = None,
) -> Manifest:
    """A valid manifest with locally-plausible hashes."""
    archived = files if files is not None else [("model.bin", 10)]
    listed = upstream if upstream is not None else archived
    return Manifest(
        repo_id=repo_id,
        requested_revision="main",
        revision=SHA,
        archived_at="2026-11-25T12:00:00+00:00",
        upstream_files=[UpstreamFile(path=path, size=size) for path, size in listed],
        files=[ArchivedFile(path=path, size=size, sha256="2" * 64) for path, size in archived],
        total_size=sum(size for _, size in archived),
        hub=hub if hub is not None else HubBlock(),
        tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
    )


def complete_model(root: Path, manifest: Manifest) -> Path:
    """A model directory with a readable manifest."""
    directory = root / model_dir_name(manifest.repo_id)
    directory.mkdir(parents=True)
    (directory / "model.bin").write_bytes(b"0" * 10)
    (directory / manifest_path(directory).name).write_text(
        manifest.model_dump_json(), encoding="utf-8"
    )
    return directory


def job_state_on_disk(config_dir: Path, repo_id: str, *, status: str | None = None) -> None:
    """A persisted job state for *repo_id*, optionally forced to a status."""
    state = new_job_state(
        repo_id=repo_id,
        requested_revision="main",
        revision=SHA,
        upstream=[UpstreamFile(path="model.bin", size=10)],
        hub=HubBlock(),
    )
    if status is not None:
        state.status = status  # type: ignore[assignment]
    write_job_state(config_dir, state)


def test_an_empty_root_is_an_empty_library(tmp_path: Path) -> None:
    result = scan_library(tmp_path / "models", tmp_path / "config")

    assert result.models == []
    assert result.skipped == []


def test_a_missing_root_is_an_empty_library_not_an_error(tmp_path: Path) -> None:
    result = scan_library(tmp_path / "does-not-exist", tmp_path / "config")

    assert result.models == []
    assert result.skipped == []


def test_a_complete_model_comes_from_its_manifest(tmp_path: Path) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    complete_model(root, make_manifest())

    (summary,) = scan_library(root, config).models

    assert summary.dir_name == "org--model"
    assert summary.state == "complete"
    assert summary.repo_id == "org/model"
    assert summary.revision == SHA
    assert summary.requested_revision == "main"
    assert summary.total_size == 10
    assert summary.partial is False
    assert summary.archived_at is not None


def test_fewer_files_than_upstream_is_partial(tmp_path: Path) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    complete_model(
        root,
        make_manifest(files=[("one.gguf", 5)], upstream=[("one.gguf", 5), ("two.gguf", 7)]),
    )

    (summary,) = scan_library(root, config).models

    assert summary.state == "complete"
    assert summary.partial is True
    assert summary.total_size == 5


def test_a_job_state_in_progress_means_in_progress(tmp_path: Path) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    (root / "org--model").mkdir(parents=True)
    job_state_on_disk(config, "org/model")

    (summary,) = scan_library(root, config).models

    assert summary.dir_name == "org--model"
    assert summary.state == "in_progress"
    assert summary.repo_id is None


def test_a_failed_job_state_means_incomplete(tmp_path: Path) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    (root / "org--model").mkdir(parents=True)
    job_state_on_disk(config, "org/model", status="failed")

    (summary,) = scan_library(root, config).models

    assert summary.state == "incomplete"


def test_a_directory_without_manifest_or_state_is_incomplete(tmp_path: Path) -> None:
    root = tmp_path / "models"
    (root / "org--model").mkdir(parents=True)
    (root / "org--model" / "leftover.safetensors").write_bytes(b"0" * 3)

    (summary,) = scan_library(root, tmp_path / "config").models

    assert summary.state == "incomplete"


def test_a_truncated_manifest_is_no_manifest(tmp_path: Path) -> None:
    root = tmp_path / "models"
    directory = root / "org--model"
    directory.mkdir(parents=True)
    manifest_file = manifest_path(directory)
    manifest_file.write_text(make_manifest().model_dump_json()[:20], encoding="utf-8")

    (summary,) = scan_library(root, tmp_path / "config").models

    assert summary.state == "incomplete"


def test_an_unreadable_job_state_is_no_state(tmp_path: Path) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    (root / "org--model").mkdir(parents=True)
    (config / "jobs").mkdir(parents=True)
    (config / "jobs" / "org--model.json").write_text("{not json", encoding="utf-8")

    (summary,) = scan_library(root, config).models

    assert summary.state == "incomplete"


def test_dot_directories_are_invisible(tmp_path: Path) -> None:
    root = tmp_path / "models"
    (root / ".cache").mkdir(parents=True)
    (root / ".hidden").mkdir(parents=True)

    result = scan_library(root, tmp_path / "config")

    assert result.models == []
    assert result.skipped == []


def test_a_symlinked_entry_is_skipped_and_reported_never_followed(tmp_path: Path) -> None:
    root, elsewhere = tmp_path / "models", tmp_path / "elsewhere"
    real = complete_model(elsewhere, make_manifest())
    root.mkdir(parents=True)
    (root / "org--model").symlink_to(real)

    result = scan_library(root, tmp_path / "config")

    assert result.models == []
    assert result.skipped == ["org--model"]


def test_a_stray_file_under_the_root_is_ignored(tmp_path: Path) -> None:
    root = tmp_path / "models"
    root.mkdir(parents=True)
    (root / "notes.txt").write_text("not a model", encoding="utf-8")

    result = scan_library(root, tmp_path / "config")

    assert result.models == []
    assert result.skipped == []


def test_entries_are_listed_by_name(tmp_path: Path) -> None:
    root = tmp_path / "models"
    complete_model(root, make_manifest(repo_id="org/beta"))
    complete_model(root, make_manifest(repo_id="org/alpha"))

    result = scan_library(root, tmp_path / "config")

    assert [summary.dir_name for summary in result.models] == ["org--alpha", "org--beta"]


def test_the_manifest_wins_over_a_leftover_job_state(tmp_path: Path) -> None:
    root, config = tmp_path / "models", tmp_path / "config"
    complete_model(root, make_manifest())
    job_state_on_disk(config, "org/model")  # as if the state removal never ran

    (summary,) = scan_library(root, config).models

    assert summary.state == "complete"
