"""The manifest contract: schema, atomic write, and unreadable-means-absent."""

import json
from pathlib import Path

import pytest

from hugging_raid.archive.manifest import (
    ArchivedFile,
    HubBlock,
    Manifest,
    ToolBlock,
    UpstreamFile,
    manifest_path,
    read_manifest,
    write_manifest,
)


def _manifest_with_files(tmp_path: Path) -> tuple[Path, Manifest]:
    model_dir = tmp_path / "org--model"
    model_dir.mkdir()
    manifest = Manifest(
        repo_id="org/model",
        requested_revision="main",
        revision="a" * 40,
        archived_at="2026-11-25T12:00:00+00:00",
        upstream_files=[
            UpstreamFile(path="README.md", size=10),
            UpstreamFile(path="model.bin", size=10),
        ],
        files=[ArchivedFile(path="model.bin", size=10, sha256="b" * 64)],
        total_size=10,
        hub=HubBlock(license="apache-2.0", tags=["test"]),
        tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
    )
    return model_dir, manifest


def _manifest(tmp_path: Path) -> tuple[Path, Manifest]:
    model_dir = tmp_path / "org--model"
    model_dir.mkdir()
    manifest = Manifest(
        repo_id="org/model",
        requested_revision="main",
        revision="a" * 40,
        archived_at="2026-11-25T12:00:00+00:00",
        upstream_files=[UpstreamFile(path="README.md", size=10)],
        files=[],
        total_size=0,
        hub=HubBlock(license="apache-2.0", tags=["test"]),
        tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
    )
    return model_dir, manifest


def test_a_written_manifest_reads_back_identically(tmp_path: Path) -> None:
    model_dir, manifest = _manifest_with_files(tmp_path)

    write_manifest(model_dir, manifest)
    del manifest

    back = read_manifest(model_dir)
    assert back is not None
    assert back.repo_id == "org/model"
    assert back.files[0].sha256 == "b" * 64
    assert back.hub.license == "apache-2.0"
    assert back.state == "complete"


def test_total_size_must_be_the_sum_of_the_files(tmp_path: Path) -> None:
    with pytest.raises(Exception, match="sum"):
        Manifest(
            repo_id="org/model",
            requested_revision="main",
            revision="a" * 40,
            archived_at="2026-11-25T12:00:00+00:00",
            upstream_files=[],
            files=[],
            total_size=5,
            hub=HubBlock(),
            tool=ToolBlock(version="0", huggingface_hub="2.4.0"),
        )


def test_the_revision_must_be_a_full_sha() -> None:
    with pytest.raises(Exception, match="40 hex"):
        Manifest(
            repo_id="org/model",
            requested_revision="main",
            revision="abcdef1",
            archived_at="2026-11-25T12:00:00+00:00",
            upstream_files=[],
            files=[],
            total_size=0,
            hub=HubBlock(),
            tool=ToolBlock(version="0", huggingface_hub="2.4.0"),
        )


def test_a_truncated_manifest_is_absent(tmp_path: Path) -> None:
    model_dir, manifest = _manifest_with_files(tmp_path)
    write_manifest(model_dir, manifest)
    # Truncate the file to its first half: a crash halfway through a write.
    path = model_dir / "hugging-raid.manifest.json"
    raw = path.read_bytes()
    path.write_bytes(raw[: len(raw) // 2])

    assert read_manifest(model_dir) is None


def test_a_manifest_that_is_not_json_is_absent(tmp_path: Path) -> None:
    model_dir, _ = _manifest(tmp_path)
    (model_dir / "hugging-raid.manifest.json").write_text("not json at all", encoding="utf-8")

    assert read_manifest(model_dir) is None


def test_a_manifest_of_a_different_schema_is_absent(tmp_path: Path) -> None:
    model_dir, _ = _manifest(tmp_path)
    path = model_dir / "hugging-raid.manifest.json"
    path.write_text('{"manifest_version": 99}', encoding="utf-8")

    assert read_manifest(model_dir) is None


def test_a_missing_manifest_is_absent(tmp_path: Path) -> None:
    assert read_manifest(tmp_path / "nothing-here") is None


def test_a_symlinked_manifest_is_absent(tmp_path: Path) -> None:
    # Rule 1 flavour (MILESTONES.md §3): a manifest that is a link is not the
    # directory's own file, and reading through it would borrow the target
    # directory's repository id, revision and sizes.
    real_dir, manifest = _manifest_with_files(tmp_path)
    write_manifest(real_dir, manifest)
    borrower = tmp_path / "org--borrower"
    borrower.mkdir()
    (borrower / "hugging-raid.manifest.json").symlink_to(manifest_path(real_dir))
    assert (borrower / "hugging-raid.manifest.json").is_symlink()

    assert read_manifest(borrower) is None


def test_no_temporary_file_is_left_behind(tmp_path: Path) -> None:
    model_dir, manifest = _manifest(tmp_path)
    write_manifest(model_dir, manifest)

    leftovers = [p.name for p in model_dir.iterdir() if p.name.startswith("hugging-raid.manifest")]
    assert leftovers == ["hugging-raid.manifest.json"]


def test_updated_at_is_optional_validated_and_backwards_compatible(tmp_path: Path) -> None:
    model_dir, manifest = _manifest(tmp_path)
    assert manifest.updated_at is None
    payload = manifest.model_dump(mode="json")
    payload.pop("updated_at", None)
    (model_dir / "hugging-raid.manifest.json").write_text(json.dumps(payload), encoding="utf-8")
    loaded = read_manifest(model_dir)
    assert loaded is not None
    assert loaded.updated_at is None

    updated = manifest.model_copy(update={"updated_at": "2026-12-12T10:00:00+00:00"})
    write_manifest(model_dir, updated)
    loaded_updated = read_manifest(model_dir)
    assert loaded_updated is not None
    assert loaded_updated.updated_at == "2026-12-12T10:00:00+00:00"

    with pytest.raises(ValueError):
        Manifest(
            repo_id="org/model",
            requested_revision="main",
            revision="a" * 40,
            archived_at="2026-11-25T12:00:00+00:00",
            updated_at="not-a-timestamp",
            upstream_files=[],
            files=[],
            total_size=0,
            hub=HubBlock(),
            tool=ToolBlock(version="0", huggingface_hub="2.4.0"),
        )


def test_upstream_files_never_carry_a_hub_stated_hash(tmp_path: Path) -> None:
    """A hash in a manifest is always computed locally (D4).

    The Hub states a SHA-256 for a file it stores with Git LFS; the model page
    shows it before archiving (``PrepareFile``), and it stops there.
    """
    model_dir, manifest = _manifest_with_files(tmp_path)

    write_manifest(model_dir, manifest)

    raw = json.loads((model_dir / "hugging-raid.manifest.json").read_text(encoding="utf-8"))
    assert raw["upstream_files"], "the fixture must list at least one upstream file"
    for entry in raw["upstream_files"]:
        assert set(entry) == {"path", "size"}
