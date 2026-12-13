"""Verify an archived model against its manifest, offline and by re-hashing.

This is the "is it still intact, years later and without the Hub" check
(MILESTONES.md, section 1). The manifest is the baseline (D3, D4): every file
it lists must be on disk, with the size it recorded and the SHA-256 it
computed locally; everything else under the model directory, except the
manifest itself and dot-directories, is extra.

Rules that shape the walk:

* nothing under the archive may be a symlink or a hard link (rule 1): a link
  is reported as such and never followed — not the file, not a directory on
  the way to it;
* dot-directories are invisible (rule 9, D13): their contents are neither
  checked nor extras;
* a model directory without a readable manifest is a distinct "no manifest"
  outcome, not an error (rule 2): the model is not archived, whatever is on
  disk.

One problem is reported per path, by priority: link problems outrank content
problems, and a size mismatch outranks a hash mismatch (there is no point
hashing a file that is already the wrong length). The result is a Pydantic
model so the UI (M6) can show it as-is.
"""

from __future__ import annotations

import hashlib
import os
import stat
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from hugging_raid.archive.manifest import MANIFEST_NAME, Manifest, read_manifest
from hugging_raid.archive.paths import model_dir_name

#: Re-hash in 1 MiB chunks: an archive holds files of many gigabytes.
_CHUNK_SIZE = 1024 * 1024

#: What can be wrong with one path, in the words a card can show.
ProblemKind = Literal[
    "no_manifest",
    "symlink",
    "hard_link",
    "missing",
    "size",
    "changed",
    "extra",
    "unreadable",
]


class VerifyProblem(BaseModel):
    """One thing wrong under a model directory.

    ``path`` is ``.`` for the model directory itself and a repository-relative
    path for everything else.
    """

    kind: ProblemKind
    path: str
    detail: str
    expected_size: int | None = None
    actual_size: int | None = None


class VerifyResult(BaseModel):
    """The outcome of verifying one model directory against its manifest."""

    model_dir: str
    #: From the manifest, the only place a repository id is truth (D3); None
    #: when there is no readable manifest.
    repo_id: str | None = None
    ok: bool
    problems: list[VerifyProblem] = Field(default_factory=list)
    #: How many files were re-hashed (the expensive part, worth showing).
    hashed: int = 0


def verify_model(models_root: Path, repo_id: str) -> VerifyResult:
    """Verify the model directory of *repo_id* under *models_root*."""
    return verify_directory(models_root / model_dir_name(repo_id))


def verify_directory(model_dir: Path) -> VerifyResult:
    """Verify one model directory against its manifest.

    A missing directory, like a directory without a readable manifest, is the
    "no manifest" outcome: not archived, so nothing to verify.
    """
    problems: list[VerifyProblem] = []
    try:
        dir_stat = os.lstat(model_dir)
    except OSError:
        return _no_manifest(model_dir, "the model directory does not exist")
    if stat.S_ISLNK(dir_stat.st_mode):
        return VerifyResult(
            model_dir=model_dir.name,
            ok=False,
            problems=[
                VerifyProblem(
                    kind="symlink",
                    path=".",
                    detail="the model directory itself is a symlink; nothing under the archive "
                    "may be a link",
                )
            ],
        )
    if not stat.S_ISDIR(dir_stat.st_mode):
        return _no_manifest(model_dir, "the model directory is not a directory")

    manifest = read_manifest(model_dir)
    if manifest is None:
        return _no_manifest(model_dir, "no readable manifest in the model directory")

    on_disk, symlinked = _walk(model_dir, problems)
    hashed = _compare(manifest, on_disk, symlinked, problems)
    problems.sort(key=lambda problem: (problem.path, problem.kind))
    return VerifyResult(
        model_dir=model_dir.name,
        repo_id=manifest.repo_id,
        ok=not problems,
        problems=problems,
        hashed=hashed,
    )


def _no_manifest(model_dir: Path, detail: str) -> VerifyResult:
    """The distinct outcome for a directory that is not archived (rule 2)."""
    return VerifyResult(
        model_dir=model_dir.name,
        ok=False,
        problems=[VerifyProblem(kind="no_manifest", path=".", detail=detail)],
    )


def _walk(model_dir: Path, problems: list[VerifyProblem]) -> tuple[dict[str, Path], set[str]]:
    """Every path under *model_dir*, and which of them are symlinks.

    Returns the repository-relative paths found on disk — symlinks included,
    flagged in the set, so `_compare` reports them as links and never as
    missing, and never stats through them — plus the set of symlinked paths.
    A symlinked directory is not descended into: what it hides shows up as
    the files that are then missing. Dot-directories are skipped whole
    (rule 9), and the manifest file is not part of the archive's own file set.
    """
    on_disk: dict[str, Path] = {}
    symlinked: set[str] = set()
    directories = [model_dir]
    while directories:
        current = directories.pop(0)
        try:
            with os.scandir(current) as iterator:
                entries = sorted(iterator, key=lambda entry: entry.name)
        except OSError as exc:
            problems.append(
                VerifyProblem(
                    kind="unreadable",
                    path=_relative(model_dir, current),
                    detail=f"the directory cannot be read: {exc}",
                )
            )
            continue
        for entry in entries:
            relative = _relative(model_dir, entry.path)
            try:
                mode = os.lstat(entry.path).st_mode
            except OSError as exc:
                problems.append(
                    VerifyProblem(
                        kind="unreadable",
                        path=relative,
                        detail=f"it cannot be inspected: {exc}",
                    )
                )
                continue
            if stat.S_ISLNK(mode):
                # Flag it and move on: what the link points at is not our
                # business, and a directory behind it stays unreached.
                symlinked.add(relative)
                on_disk[relative] = Path(entry.path)
                continue
            if stat.S_ISDIR(mode):
                if entry.name.startswith("."):
                    continue  # rule 9: dot-directories are invisible
                directories.append(Path(entry.path))
                continue
            if entry.name == MANIFEST_NAME and Path(entry.path).parent == model_dir:
                continue  # ours, not the repository's
            on_disk[relative] = Path(entry.path)
    return on_disk, symlinked


def _symlink_problem(relative: str) -> VerifyProblem:
    return VerifyProblem(
        kind="symlink",
        path=relative,
        detail="nothing under the archive may be a symlink; it was not followed",
    )


def _compare(
    manifest: Manifest,
    on_disk: dict[str, Path],
    symlinked: set[str],
    problems: list[VerifyProblem],
) -> int:
    """The manifest's file list against what the walk found.

    Returns how many files were re-hashed. ``on_disk`` is consumed: what is
    left after the manifest's files are popped is the extras. A symlink is
    reported as exactly that — never followed, never also missing, extra or
    changed — and a hard link likewise outranks any content verdict.
    """
    hashed = 0
    for archived in manifest.files:
        path = archived.path
        actual = on_disk.pop(path, None)
        if actual is None:
            problems.append(
                VerifyProblem(
                    kind="missing",
                    path=path,
                    detail="the manifest lists this file and it is not on disk",
                    expected_size=archived.size,
                )
            )
            continue
        if path in symlinked:
            problems.append(_symlink_problem(path))
            continue
        try:
            link_problem = _link_problem(actual, path)
            if link_problem is not None:
                problems.append(link_problem)
                continue
            actual_size = actual.stat().st_size
            if actual_size != archived.size:
                problems.append(
                    VerifyProblem(
                        kind="size",
                        path=path,
                        detail="the file on disk is not the size the manifest recorded",
                        expected_size=archived.size,
                        actual_size=actual_size,
                    )
                )
                continue  # hashing a wrong-length file proves nothing new
            digest = _sha256(actual)
        except OSError as exc:
            problems.append(
                VerifyProblem(kind="unreadable", path=path, detail=f"it cannot be read: {exc}")
            )
            continue
        hashed += 1
        if digest != archived.sha256:
            problems.append(
                VerifyProblem(
                    kind="changed",
                    path=path,
                    detail="the bytes on disk no longer match the manifest's SHA-256",
                    expected_size=archived.size,
                    actual_size=actual_size,
                )
            )
    # Whatever is left was not in the manifest.
    for path, actual in sorted(on_disk.items()):
        if path in symlinked:
            problems.append(_symlink_problem(path))
            continue
        try:
            link_problem = _link_problem(actual, path)
            if link_problem is not None:
                problems.append(link_problem)
                continue
            actual_size = actual.stat().st_size
        except OSError as exc:
            problems.append(
                VerifyProblem(kind="unreadable", path=path, detail=f"it cannot be read: {exc}")
            )
            continue
        problems.append(
            VerifyProblem(
                kind="extra",
                path=path,
                detail="this file is on disk but not in the manifest",
                actual_size=actual_size,
            )
        )
    return hashed


def _link_problem(path: Path, relative: str) -> VerifyProblem | None:
    """A hard-link problem for *path* (symlinks never reach the walk's output)."""
    if path.stat().st_nlink > 1:
        return VerifyProblem(
            kind="hard_link",
            path=relative,
            detail="this file is a hard link; an archived file must have exactly one name",
        )
    return None


def _sha256(path: Path) -> str:
    """The SHA-256 of *path*, in 1 MiB chunks."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(_CHUNK_SIZE):
            digest.update(chunk)
    return digest.hexdigest()


def _relative(model_dir: Path, path: str | Path) -> str:
    """*path* as a repository-relative POSIX path, for the manifest's vocabulary."""
    return Path(path).relative_to(model_dir).as_posix()
