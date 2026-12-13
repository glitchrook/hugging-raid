"""Read the two volumes of a deployed container and print facts as JSON.

This runs inside the image under test, as root, with both volumes mounted
read-only. It takes its expectations as one JSON argument, makes no verdicts,
and writes exactly one JSON document to stdout: the assertions belong to the
test, where a failure reads well.
"""

from __future__ import annotations

import hashlib
import json
import os
import stat
import sys
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Literal, TypedDict, cast

MODELS_ROOT = Path("/models")
CONFIG_ROOT = Path("/config")
MANIFEST_NAME = "hugging-raid.manifest.json"
JOBS_DIRECTORY = "jobs"
CHUNK_SIZE = 1024 * 1024


class EntryFact(TypedDict):
    """One entry, described without following it."""

    path: str
    kind: Literal["file", "directory", "symlink", "other"]
    uid: int
    gid: int
    mode: str
    size: int
    nlink: int
    sha256: str | None
    target: str | None


class JsonFact(TypedDict):
    """A JSON file on a volume, read without following a link."""

    readable: bool
    data: object | None
    error: str | None


class ModelFact(TypedDict):
    """One expected model directory and the facts the test needs."""

    dir_name: str
    directory: EntryFact
    manifest: JsonFact
    expected_files: list[EntryFact]
    entries: list[EntryFact]
    all_entries: list[EntryFact]
    links: list[EntryFact]


class VolumeFacts(TypedDict):
    """The one JSON document this script prints."""

    models_root: list[EntryFact]
    models: list[ModelFact]
    config_root: EntryFact
    config_entries: list[EntryFact]
    jobs_entries: list[EntryFact]
    job_states: dict[str, JsonFact]


class ExpectedFile(TypedDict):
    """One file the test expects the volume to hold."""

    path: str
    size: int


class ExpectedModel(TypedDict):
    """One model directory the test asks this script to describe."""

    dir_name: str
    files: list[ExpectedFile]


class Expectations(TypedDict):
    """The JSON argument the test passes."""

    models: list[ExpectedModel]


def _kind(mode: int) -> Literal["file", "directory", "symlink", "other"]:
    if stat.S_ISLNK(mode):
        return "symlink"
    if stat.S_ISDIR(mode):
        return "directory"
    if stat.S_ISREG(mode):
        return "file"
    return "other"


def _entry(path: Path, relative: str, *, hash_file: bool) -> EntryFact:
    metadata = os.lstat(path)
    kind = _kind(metadata.st_mode)
    sha256: str | None = None
    if hash_file and kind == "file":
        sha256 = _sha256(path)
    target: str | None = None
    if kind == "symlink":
        target = os.readlink(path)
    return EntryFact(
        path=relative,
        kind=kind,
        uid=metadata.st_uid,
        gid=metadata.st_gid,
        mode=f"{stat.S_IMODE(metadata.st_mode):04o}",
        size=metadata.st_size,
        nlink=metadata.st_nlink,
        sha256=sha256,
        target=target,
    )


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    with os.fdopen(descriptor, "rb") as stream:
        while True:
            chunk = stream.read(CHUNK_SIZE)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _json_fact(path: Path) -> JsonFact:
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as exc:
        return JsonFact(readable=False, data=None, error=str(exc))
    try:
        with os.fdopen(descriptor, "r", encoding="utf-8") as stream:
            data: object = json.load(stream)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return JsonFact(readable=False, data=None, error=str(exc))
    return JsonFact(readable=True, data=data, error=None)


def _walk(
    directory: Path, prefix: str, ignored: bool, *, hash_files: bool
) -> Iterator[tuple[EntryFact, bool]]:
    for child in sorted(directory.iterdir(), key=lambda item: item.name):
        relative = f"{prefix}{child.name}"
        entry = _entry(child, relative, hash_file=hash_files)
        child_ignored = ignored or (entry["kind"] == "directory" and child.name.startswith("."))
        yield entry, child_ignored
        if entry["kind"] == "directory":
            yield from _walk(child, f"{relative}/", child_ignored, hash_files=hash_files)


def _root_entries(root: Path) -> list[EntryFact]:
    return [
        _entry(child, child.name, hash_file=False)
        for child in sorted(root.iterdir(), key=lambda item: item.name)
    ]


def _expected_files(directory: Path, files: Sequence[ExpectedFile]) -> list[EntryFact]:
    facts: list[EntryFact] = []
    for expected in files:
        path = directory / expected["path"]
        try:
            os.lstat(path)
        except OSError:
            continue
        facts.append(_entry(path, expected["path"], hash_file=True))
    return facts


def _model_fact(directory: Path, expected: ExpectedModel) -> ModelFact:
    walked = list(_walk(directory, "", False, hash_files=True))
    all_entries = [entry for entry, _ in walked]
    links = [
        entry
        for entry in all_entries
        if entry["kind"] == "symlink" or (entry["kind"] == "file" and entry["nlink"] > 1)
    ]
    return ModelFact(
        dir_name=expected["dir_name"],
        directory=_entry(directory, "", hash_file=False),
        manifest=_json_fact(directory / MANIFEST_NAME),
        expected_files=_expected_files(directory, expected["files"]),
        entries=[entry for entry, ignored in walked if not ignored],
        all_entries=all_entries,
        links=links,
    )


def _model_facts(root: Path, expectations: Expectations) -> list[ModelFact]:
    facts: list[ModelFact] = []
    for expected in expectations["models"]:
        directory = root / expected["dir_name"]
        try:
            metadata = os.lstat(directory)
        except OSError:
            continue
        if stat.S_ISDIR(metadata.st_mode):
            facts.append(_model_fact(directory, expected))
    return facts


def _config_entries(root: Path) -> list[EntryFact]:
    return [entry for entry, _ in _walk(root, "", False, hash_files=False)]


def _job_states(entries: Sequence[EntryFact]) -> dict[str, JsonFact]:
    states: dict[str, JsonFact] = {}
    for entry in entries:
        if entry["path"].startswith(f"{JOBS_DIRECTORY}/") and entry["path"].endswith(".json"):
            states[entry["path"]] = _json_fact(CONFIG_ROOT / entry["path"])
    return states


def _expectations() -> Expectations:
    if len(sys.argv) != 2:
        raise ValueError("usage: volume_check.py <expectations-json>")
    raw: object = json.loads(sys.argv[1])
    if not isinstance(raw, dict) or not isinstance(raw.get("models"), list):
        raise ValueError("the expectations must contain a list of models")
    return cast(Expectations, raw)


def main() -> None:
    expectations = _expectations()
    config_entries = _config_entries(CONFIG_ROOT)
    jobs_entries = [
        entry for entry in config_entries if entry["path"].startswith(f"{JOBS_DIRECTORY}/")
    ]
    facts = VolumeFacts(
        models_root=_root_entries(MODELS_ROOT),
        models=_model_facts(MODELS_ROOT, expectations),
        config_root=_entry(CONFIG_ROOT, "", hash_file=False),
        config_entries=config_entries,
        jobs_entries=jobs_entries,
        job_states=_job_states(config_entries),
    )
    print(json.dumps(facts, sort_keys=True))


if __name__ == "__main__":
    main()
