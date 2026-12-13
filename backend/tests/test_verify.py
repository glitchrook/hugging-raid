"""Verifying an archived model against its manifest (offline, by re-hash).

Each test builds a small honest archive — files plus a manifest written by
`write_manifest`, with hashes this test computed — and then breaks exactly one
thing. The M1 "done when" line at stake: *verify fails after one byte of a
file changes*.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from hugging_raid.archive.manifest import (
    ArchivedFile,
    HubBlock,
    Manifest,
    ToolBlock,
    UpstreamFile,
    write_manifest,
)
from hugging_raid.archive.verify import VerifyResult, verify_directory, verify_model

REPO_ID = "org/model"
REVISION = "a" * 40


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()


class ArchiveBuilder:
    """A tiny model directory with a matching manifest."""

    def __init__(self, root: Path, name: str = "org--model") -> None:
        self.dir = root / name
        self.dir.mkdir(parents=True)
        self._files: dict[str, bytes] = {}

    def add(self, path: str, content: bytes) -> None:
        destination = self.dir / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(content)
        self._files[path] = content

    def seal(self) -> Manifest:
        """Write the manifest last (rule 2), over what is on disk right now."""
        manifest = Manifest(
            repo_id=REPO_ID,
            requested_revision="main",
            revision=REVISION,
            archived_at="2026-11-25T12:00:00+00:00",
            upstream_files=[
                UpstreamFile(path=path, size=len(data)) for path, data in self._files.items()
            ],
            files=[
                ArchivedFile(path=path, size=len(data), sha256=_sha256(self.dir / path))
                for path, data in self._files.items()
            ],
            total_size=sum(len(data) for data in self._files.values()),
            hub=HubBlock(license="apache-2.0", tags=["test"]),
            tool=ToolBlock(version="0.1.0.dev0", huggingface_hub="2.4.0"),
        )
        write_manifest(self.dir, manifest)
        return manifest


def _build(root: Path, name: str = "org--model") -> ArchiveBuilder:
    builder = ArchiveBuilder(root, name)
    builder.add("README.md", b"read me")
    builder.add("sub/model.bin", b"weights" * 100)
    builder.add("config.json", b"{}")
    builder.seal()
    return builder


def _kinds(result: VerifyResult) -> list[tuple[str, str]]:
    return [(problem.kind, problem.path) for problem in result.problems]


class TestIntact:
    def test_an_honest_archive_verifies(self, tmp_path: Path) -> None:
        _build(tmp_path)
        result = verify_directory(tmp_path / "org--model")
        assert result.ok is True
        assert result.problems == []
        assert result.repo_id == REPO_ID
        assert result.hashed == 3  # every archived file, re-hashed

    def test_the_manifest_itself_is_not_an_extra(self, tmp_path: Path) -> None:
        _build(tmp_path)
        result = verify_directory(tmp_path / "org--model")
        assert all("manifest" not in (problem.path or "") for problem in result.problems)

    def test_dot_directories_are_invisible(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        junk = builder.dir / ".cache/huggingface/metadata"
        junk.mkdir(parents=True)
        (junk / "trees.json").write_text("{}", encoding="utf-8")
        result = verify_directory(builder.dir)
        assert result.ok is True

    def test_verify_model_resolves_the_directory_from_the_repo_id(self, tmp_path: Path) -> None:
        _build(tmp_path)
        result = verify_model(tmp_path, REPO_ID)
        assert result.ok is True
        assert result.model_dir == "org--model"


class TestBrokenContent:
    def test_one_flipped_byte_fails_the_verify(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        target = builder.dir / "sub/model.bin"
        raw = bytearray(target.read_bytes())
        raw[len(raw) // 2] ^= 0xFF  # same size, different bytes
        target.write_bytes(bytes(raw))
        result = verify_directory(builder.dir)
        assert result.ok is False
        assert ("changed", "sub/model.bin") in _kinds(result)

    def test_a_missing_file(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        (builder.dir / "README.md").unlink()
        result = verify_directory(builder.dir)
        assert ("missing", "README.md") in _kinds(result)

    def test_a_truncated_file_is_a_size_problem(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        target = builder.dir / "sub/model.bin"
        target.write_bytes(target.read_bytes()[:10])
        result = verify_directory(builder.dir)
        problems = {problem.path: problem for problem in result.problems}
        assert problems["sub/model.bin"].kind == "size"
        assert problems["sub/model.bin"].expected_size == 700
        assert problems["sub/model.bin"].actual_size == 10

    def test_an_extra_file(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        (builder.dir / "leftover.txt").write_text("where did this come from", encoding="utf-8")
        result = verify_directory(builder.dir)
        assert ("extra", "leftover.txt") in _kinds(result)

    def test_a_file_in_a_missing_directory_is_missing(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        (builder.dir / "sub/model.bin").unlink()
        (builder.dir / "sub").rmdir()
        result = verify_directory(builder.dir)
        assert ("missing", "sub/model.bin") in _kinds(result)

    def test_a_size_mismatch_is_reported_without_hashing(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        target = builder.dir / "README.md"
        target.write_bytes(b"read me, longer now")  # different size AND bytes
        result = verify_directory(builder.dir)
        assert ("size", "README.md") in _kinds(result)
        assert ("changed", "README.md") not in _kinds(result)
        assert result.hashed == 2  # the other two files, not this one

    @pytest.mark.needs_non_root
    def test_an_unreadable_file_is_a_problem_not_a_crash(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        target = builder.dir / "README.md"
        target.chmod(0o000)  # stat succeeds, reading for the hash does not
        try:
            result = verify_directory(builder.dir)
        finally:
            target.chmod(0o644)
        assert result.ok is False
        assert ("unreadable", "README.md") in _kinds(result)
        assert result.hashed == 2  # the readable ones still were


class TestLinks:
    def test_a_symlinked_file_is_reported_and_not_followed(self, tmp_path: Path) -> None:
        outside = tmp_path / "outside.bin"
        outside.write_bytes(b"not archive content")
        builder = _build(tmp_path)
        target = builder.dir / "sub/model.bin"
        target.unlink()
        target.symlink_to(outside)
        result = verify_directory(builder.dir)
        assert ("symlink", "sub/model.bin") in _kinds(result)
        # The link was not followed into the comparison.
        assert ("changed", "sub/model.bin") not in _kinds(result)
        assert ("missing", "sub/model.bin") not in _kinds(result)

    def test_a_symlinked_directory_hides_its_files_as_missing(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        real = tmp_path / "elsewhere"
        real.mkdir()
        (real / "model.bin").write_bytes(b"elsewhere")
        (builder.dir / "sub/model.bin").unlink()
        (builder.dir / "sub").rmdir()
        (builder.dir / "sub").symlink_to(real)
        result = verify_directory(builder.dir)
        kinds = _kinds(result)
        assert ("symlink", "sub") in kinds
        assert ("missing", "sub/model.bin") in kinds

    def test_a_hard_linked_file_is_reported(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        target = builder.dir / "README.md"
        os.link(target, tmp_path / "second-name.md")
        result = verify_directory(builder.dir)
        assert ("hard_link", "README.md") in _kinds(result)

    def test_the_model_directory_itself_being_a_symlink(self, tmp_path: Path) -> None:
        _build(tmp_path)
        honest = tmp_path / "org--model"
        elsewhere = tmp_path / "elsewhere"
        elsewhere.mkdir()
        honest.rename(elsewhere / "stolen")
        honest.symlink_to(elsewhere / "stolen")
        result = verify_directory(honest)
        assert result.ok is False
        assert result.problems[0].kind == "symlink"
        assert result.problems[0].path == "."


class TestNoManifest:
    def test_a_directory_without_a_manifest_is_not_archived(self, tmp_path: Path) -> None:
        builder = ArchiveBuilder(tmp_path)
        builder.add("model.bin", b"some bytes")  # never sealed
        result = verify_directory(builder.dir)
        assert result.ok is False
        assert result.problems[0].kind == "no_manifest"
        assert result.repo_id is None

    def test_a_missing_directory_is_the_same_outcome(self, tmp_path: Path) -> None:
        result = verify_directory(tmp_path / "never-existed")
        assert result.problems[0].kind == "no_manifest"

    def test_verify_model_on_an_unarchived_repo_id(self, tmp_path: Path) -> None:
        result = verify_model(tmp_path, REPO_ID)
        assert result.ok is False
        assert result.problems[0].kind == "no_manifest"
        assert result.model_dir == "org--model"


class TestNames:
    def test_paths_are_repository_relative_and_posix(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        (builder.dir / "deeper/nested/extra.txt").parent.mkdir(parents=True)
        (builder.dir / "deeper/nested/extra.txt").write_text("x", encoding="utf-8")
        result = verify_directory(builder.dir)
        assert ("extra", "deeper/nested/extra.txt") in _kinds(result)

    def test_problems_are_sorted_by_path(self, tmp_path: Path) -> None:
        builder = _build(tmp_path)
        (builder.dir / "README.md").unlink()
        (builder.dir / "aaa-extra.txt").write_text("x", encoding="utf-8")
        (builder.dir / "config.json").unlink()
        result = verify_directory(builder.dir)
        assert [problem.path for problem in result.problems] == [
            "README.md",
            "aaa-extra.txt",
            "config.json",
        ]
