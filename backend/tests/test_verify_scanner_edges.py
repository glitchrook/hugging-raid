"""Verify and scanner corners: the library's own metadata, a linked manifest.

D5 and rule 9 decide the first block: everything under a dot-directory is
invisible to verify, while the temporary manifest a crash leaves behind is a
real surprise on disk and must be reported. The linked-manifest block is the
rule 1 flavour of a manifest that is not the directory's own file.
"""

from __future__ import annotations

from pathlib import Path

from hugging_raid.archive.manifest import (
    MANIFEST_NAME,
    HubBlock,
    Manifest,
    ToolBlock,
    UpstreamFile,
    write_manifest,
)
from hugging_raid.archive.scanner import scan_library
from hugging_raid.archive.verify import VerifyResult, verify_directory
from tests.test_scanner import complete_model, make_manifest
from tests.test_verify import ArchiveBuilder

REV = "f" * 40


def _honest(root: Path, name: str = "org--model") -> ArchiveBuilder:
    builder = ArchiveBuilder(root, name)
    builder.add("README.md", b"read me")
    builder.add("sub/model.bin", b"weights" * 100)
    builder.add("config.json", b"{}")
    builder.seal()
    return builder


def _kinds(result: VerifyResult) -> list[tuple[str, str]]:
    return [(problem.kind, problem.path) for problem in result.problems]


# -- D5: the library's own metadata is invisible, our tmp file is not --------------


def test_the_librarys_own_metadata_and_incomplete_parts_are_invisible(tmp_path: Path) -> None:
    builder = _honest(tmp_path)
    cache = builder.dir / ".cache" / "huggingface"
    metadata = cache / "metadata" / "sub"
    metadata.mkdir(parents=True)
    (metadata / "model.bin.metadata").write_text("lfs", encoding="utf-8")
    trees = cache / "trees"
    trees.mkdir()
    (trees / f"{REV}.json").write_text("{}", encoding="utf-8")
    (cache / "sub" / "model.bin.incomplete").parent.mkdir(parents=True, exist_ok=True)
    (cache / "sub" / "model.bin.incomplete").write_bytes(b"part of the file")

    result = verify_directory(builder.dir)

    assert result.ok is True
    assert result.problems == []
    assert result.hashed == 3, "the three real files are still re-hashed"


def test_the_tmp_manifest_a_crash_left_behind_is_reported_as_extra(tmp_path: Path) -> None:
    builder = _honest(tmp_path)
    (builder.dir / f"{MANIFEST_NAME}.tmp-1234").write_text("{ half writt", encoding="utf-8")

    result = verify_directory(builder.dir)

    assert result.ok is False
    assert ("extra", f"{MANIFEST_NAME}.tmp-1234") in _kinds(result)


# -- (o): a manifest that is itself a symlink --------------------------------------


def test_a_symlinked_manifest_does_not_make_the_directory_complete(tmp_path: Path) -> None:
    # Rule 1 flavour, MILESTONES.md §3: read_manifest never follows a link, so a
    # symlinked manifest is no manifest and org--b stays incomplete, borrowing
    # no repository id, revision or file list from org--a. Only real files may
    # live under /models, and a directory copied elsewhere would not carry a
    # linked manifest anyway.
    root = tmp_path / "models"
    root.mkdir(parents=True)
    complete_model(root, make_manifest(repo_id="org/a"))
    other = root / "org--b"
    other.mkdir()
    (other / "model.bin").write_bytes(b"other bytes")
    (other / MANIFEST_NAME).symlink_to(root / "org--a" / MANIFEST_NAME)
    assert (other / MANIFEST_NAME).is_symlink()

    result = scan_library(root, tmp_path / "config")

    summary = [model for model in result.models if model.dir_name == "org--b"]
    assert len(summary) == 1
    assert summary[0].state == "incomplete", (
        f"a symlinked manifest must not complete the directory: got "
        f"{summary[0].state!r} with repo_id {summary[0].repo_id!r}"
    )
    assert summary[0].repo_id is None  # nothing is borrowed through the link


def test_verify_of_a_directory_with_a_symlinked_manifest_is_not_ok(tmp_path: Path) -> None:
    root = tmp_path / "models"
    root.mkdir(parents=True)
    complete_model(root, make_manifest(repo_id="org/a"))
    other = root / "org--b"
    other.mkdir()
    (other / "model.bin").write_bytes(b"other bytes")
    (other / MANIFEST_NAME).symlink_to(root / "org--a" / MANIFEST_NAME)

    result = verify_directory(other)

    assert result.ok is False
    # The link is invisible to read_manifest, so verify sees a directory with
    # no manifest of its own — not a symlink problem of its own.
    assert _kinds(result) == [("no_manifest", ".")]


# -- (p): degenerate manifests -------------------------------------------------------


def test_a_manifest_with_an_empty_files_list_verifies_only_an_empty_directory(
    tmp_path: Path,
) -> None:
    directory = tmp_path / "org--empty"
    directory.mkdir(parents=True)
    write_manifest(
        directory,
        Manifest(
            repo_id="org/empty",
            requested_revision="main",
            revision=REV,
            archived_at="2026-11-25T12:00:00+00:00",
            upstream_files=[UpstreamFile(path="model.bin", size=10)],
            files=[],
            total_size=0,
            hub=HubBlock(),
            tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
        ),
    )

    intact = verify_directory(directory)
    assert intact.ok is True
    assert intact.hashed == 0
    assert intact.problems == []

    (directory / "stray.bin").write_bytes(b"x")
    broken = verify_directory(directory)
    assert broken.ok is False
    assert ("extra", "stray.bin") in _kinds(broken)
