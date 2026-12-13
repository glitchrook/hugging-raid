"""The scan's copy of the library: one file per model directory (D29).

The archive root can sit on disks that spin down. Reading the manifest, and
the repository's ``config.json`` files the classifier reads, then takes
seconds per model (owner, 2026-12-09), for a page load and for every open row.
So the library is read from copies under ``/config/details/``: the list as
well as each Detail, and the page is polled without waking a disk.

A copy is a cache and never the truth (D3, hard rule 2). ``refresh_all_copies``
is the one thing that looks at the disks: at startup, when the owner asks for
it, and for a request that says ``scan=true``. Everything the app does itself
keeps the copies current without it: a job that starts writes its model's
copy, one that has written a manifest refreshes it, a deleted model loses it.
So a folder added, removed or changed by hand is noticed at the next real
scan and not before. ``verify`` and a new job never read a copy.
"""

from __future__ import annotations

import logging
import os
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from hugging_raid.archive.manifest import Manifest, read_manifest
from hugging_raid.archive.paths import validate_model_dir_name
from hugging_raid.archive.scanner import ScanResult, scan_library
from hugging_raid.classify.classifier import Classification, classify
from hugging_raid.classify.reader import repository_file_reader

logger = logging.getLogger(__name__)

DETAILS_DIRECTORY = "details"
DETAILS_SUFFIX = ".json"


class DetailCache(BaseModel):
    """One model directory as the last scan, or the last job, left it.

    A complete archive holds its manifest and the labels the classifier
    derived; anything else (a download that has not finished, or stopped) is
    ``incomplete`` and holds nothing else.
    """

    dir_name: str
    state: Literal["complete", "incomplete"] = "complete"
    manifest: Manifest | None = None
    # The classifier's answer for that manifest, ``unknown`` included.
    format: list[str] = Field(default_factory=list)
    quantization: list[str] = Field(default_factory=list)
    runtime: list[str] = Field(default_factory=list)

    def classification(self) -> Classification:
        return Classification(
            format=self.format, quantization=self.quantization, runtime=self.runtime
        )


def details_dir(config_dir: Path) -> Path:
    """The directory every copy lives in."""
    return config_dir / DETAILS_DIRECTORY


def read_detail_cache(config_dir: Path, dir_name: str) -> DetailCache | None:
    """The copy of one model, or None when there is none to trust.

    A missing file is silence; one that cannot be read or does not satisfy
    ``DetailCache`` is a warning and then absent: the caller reads the archive.
    """
    safe = validate_model_dir_name(dir_name)
    path = details_dir(config_dir) / (safe + DETAILS_SUFFIX)
    if path.is_symlink() or not path.exists():
        return None
    try:
        return DetailCache.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("the copy of %s cannot be read and is ignored: %s", safe, exc)
        return None


def list_detail_caches(config_dir: Path) -> list[DetailCache]:
    """Every copy, by directory name; one that cannot be read is skipped."""
    try:
        paths = sorted(details_dir(config_dir).iterdir())
    except OSError:
        return []
    caches: list[DetailCache] = []
    for path in paths:
        if path.is_symlink() or not path.name.endswith(DETAILS_SUFFIX):
            continue
        cache = read_detail_cache(config_dir, path.name[: -len(DETAILS_SUFFIX)])
        if cache is not None:
            caches.append(cache)
    return caches


def has_detail_caches(config_dir: Path) -> bool:
    """Is there at least one copy? None at all means the disks were never read."""
    try:
        return any(path.suffix == DETAILS_SUFFIX for path in details_dir(config_dir).iterdir())
    except OSError:
        return False


def write_detail_cache(
    config_dir: Path, dir_name: str, manifest: Manifest, classification: Classification
) -> None:
    """Keep one archived model as it was just read, atomically, if that changed."""
    write_copy(
        config_dir,
        DetailCache(
            dir_name=validate_model_dir_name(dir_name),
            manifest=manifest,
            format=list(classification.format),
            quantization=list(classification.quantization),
            runtime=list(classification.runtime),
        ),
    )


def ensure_incomplete_copy(config_dir: Path, dir_name: str) -> None:
    """Make sure the library knows this model directory, as unfinished.

    What a job does when it starts: its row exists from then on, before the
    directory itself does. A complete archive's copy is left alone, as for an
    Update of one.
    """
    safe = validate_model_dir_name(dir_name)
    existing = read_detail_cache(config_dir, safe)
    if existing is not None and existing.state == "complete":
        return
    write_copy(config_dir, DetailCache(dir_name=safe, state="incomplete"))


def write_copy(config_dir: Path, cache: DetailCache) -> None:
    """Write one copy atomically, and only when its content changed.

    A copy that already holds exactly this is left alone, so a scan of an
    unchanged library writes nothing. Failing to write is a warning: the next
    read falls back to the archive, slowly, as before.
    """
    safe = cache.dir_name
    payload = cache.model_dump_json(indent=2) + "\n"
    directory = details_dir(config_dir)
    destination = directory / (safe + DETAILS_SUFFIX)
    try:
        if destination.is_symlink():
            destination.unlink()
        elif destination.exists() and destination.read_text(encoding="utf-8") == payload:
            return
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=directory,
            prefix=f"{safe}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            try:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(temporary, destination)
            except BaseException:
                temporary.unlink(missing_ok=True)
                raise
    except OSError as exc:
        logger.warning("the copy of %s could not be written: %s", safe, exc)


def refresh_detail_cache(config_dir: Path, dir_name: str, model_dir: Path) -> None:
    """Read one archive now and keep its copy: what a finished job does.

    The disks are awake at that moment (the job has just written there), so
    this is the cheap time to read the manifest and the classifier's files.
    """
    manifest = read_manifest(model_dir)
    if manifest is None:
        ensure_incomplete_copy(config_dir, dir_name)
        return
    write_detail_cache(
        config_dir, dir_name, manifest, classify(manifest, repository_file_reader(model_dir))
    )


def refresh_all_copies(models_root: Path, config_dir: Path) -> ScanResult:
    """Scan the archive root for real, and make the copies say exactly that."""
    result = scan_library(models_root, config_dir)
    for summary in result.models:
        if summary.state == "complete":
            refresh_detail_cache(config_dir, summary.dir_name, models_root / summary.dir_name)
        else:
            ensure_incomplete_copy(config_dir, summary.dir_name)
    prune_detail_cache(config_dir, {summary.dir_name for summary in result.models})
    return result


def remove_detail_cache(config_dir: Path, dir_name: str) -> None:
    """Forget one model's copy; a missing one is not an error."""
    safe = validate_model_dir_name(dir_name)
    (details_dir(config_dir) / (safe + DETAILS_SUFFIX)).unlink(missing_ok=True)


def prune_detail_cache(config_dir: Path, kept: set[str]) -> None:
    """Forget every copy of a model directory the last scan did not see.

    Only plain ``<name>.json`` files are touched; a symlink is never followed.
    """
    directory = details_dir(config_dir)
    try:
        entries = list(directory.iterdir())
    except OSError:
        return
    for entry in entries:
        if entry.is_symlink() or not entry.name.endswith(DETAILS_SUFFIX):
            continue
        if entry.name[: -len(DETAILS_SUFFIX)] not in kept:
            entry.unlink(missing_ok=True)
