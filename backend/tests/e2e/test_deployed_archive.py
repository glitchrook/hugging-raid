"""The M3 volume gate, read from the volumes and not from the API."""

from __future__ import annotations

import json
from pathlib import PurePosixPath
from typing import TypedDict

import pytest

from hugging_raid.archive.paths import model_dir_name
from tests.e2e.conftest import Deployment
from tests.e2e.volume_check import (
    EntryFact,
    ExpectedModel,
    JsonFact,
    ModelFact,
    VolumeFacts,
)

pytestmark = pytest.mark.e2e

SAFETENSORS_REPO = "hf-internal-testing/tiny-random-Bert-safetensors"
SAFETENSORS_FILE = "model.safetensors"
SAFETENSORS_SIZE = 524_633
SAFETENSORS_COUNT = 3

GGUF_REPO = "ggml-org/models"
GGUF_FILE = "tinyllamas/stories260K.gguf"
GGUF_SIZE = 1_185_376

DIFFUSERS_REPO = "hf-internal-testing/tiny-stable-diffusion-torch"
DIFFUSERS_FILE = "model_index.json"
DIFFUSERS_SIZE = 506

MANIFEST_NAME = "hugging-raid.manifest.json"
#: The one directory that does not follow the umask: HOME, which the entrypoint
#: makes 0700 on purpose (entrypoint.py, prepare_home).
PRIVATE_DIRECTORIES = frozenset({"/config/home"})
PUID = 1001
PGID = 1002
FILE_MODE = "0664"
DIRECTORY_MODE = "0775"


class Repository(TypedDict):
    """One tiny repository the suite archives through the API."""

    repo_id: str
    dir_name: str
    selected_files: list[str] | None
    expected_file_count: int
    known_file: str
    known_size: int


REPOSITORIES = [
    Repository(
        repo_id=SAFETENSORS_REPO,
        dir_name=model_dir_name(SAFETENSORS_REPO),
        selected_files=None,
        expected_file_count=SAFETENSORS_COUNT,
        known_file=SAFETENSORS_FILE,
        known_size=SAFETENSORS_SIZE,
    ),
    Repository(
        repo_id=GGUF_REPO,
        dir_name=model_dir_name(GGUF_REPO),
        selected_files=[GGUF_FILE],
        expected_file_count=1,
        known_file=GGUF_FILE,
        known_size=GGUF_SIZE,
    ),
    Repository(
        repo_id=DIFFUSERS_REPO,
        dir_name=model_dir_name(DIFFUSERS_REPO),
        selected_files=[DIFFUSERS_FILE],
        expected_file_count=1,
        known_file=DIFFUSERS_FILE,
        known_size=DIFFUSERS_SIZE,
    ),
]


def test_three_tiny_repositories_leave_a_complete_archive_on_the_volume(
    deployment: Deployment,
) -> None:
    """Archive all three fixtures, then judge only what is on the volumes.

    The worker deliberately leaves an empty ``/config/jobs`` directory; this
    asserts that no state file or other child remains below it.
    """
    expected = _expected_models()
    for repository in REPOSITORIES:
        started = deployment.start_archive(repository["repo_id"], repository["selected_files"])
        assert started["dir_name"] == repository["dir_name"]
        deployment.wait_for_job(repository["repo_id"], repository["dir_name"])

    facts = deployment.read_volume({"models": expected})
    _assert_archive_root(facts, expected)
    for repository in REPOSITORIES:
        model = _model_fact(facts, repository["dir_name"])
        _assert_model_contract(
            model,
            _expected_model(repository),
            repository["expected_file_count"],
            "",
        )
    _assert_ownership(facts, "")
    assert facts["jobs_entries"] == [], facts["jobs_entries"]


def test_a_sigkill_during_a_download_resumes_and_completes_the_archive(
    deployment: Deployment,
) -> None:
    """Kill PID 1 with SIGKILL while a real download has bytes in progress."""
    repository = REPOSITORIES[0]
    started = deployment.start_archive(repository["repo_id"], None)
    assert started["dir_name"] == repository["dir_name"]
    running = deployment.wait_for_running_bytes(repository["repo_id"], repository["dir_name"])
    if running is None:
        pytest.skip(
            "the safetensors download finished before SIGKILL landed; the restart was not exercised"
        )

    deployment.kill()
    before = deployment.read_volume({"models": [_expected_model(repository)]})
    state_key = f"jobs/{repository['dir_name']}.json"
    state = before["job_states"].get(state_key)
    context = (
        f"job view at kill: {json.dumps(running, sort_keys=True)}; "
        f"persisted state at kill: {json.dumps(state, sort_keys=True)}"
    )
    if _manifest_is_complete(before, repository["dir_name"]) or _all_files_downloaded(state):
        pytest.skip(
            "the safetensors download finished before SIGKILL landed; "
            f"the restart was not exercised ({context})"
        )

    deployment.start()
    deployment.wait_for_job(repository["repo_id"], repository["dir_name"])
    facts = deployment.read_volume({"models": [_expected_model(repository)]})
    _assert_archive_root(facts, [_expected_model(repository)])
    _assert_model_contract(
        _model_fact(facts, repository["dir_name"]),
        _expected_model(repository),
        repository["expected_file_count"],
        context,
    )
    _assert_ownership(facts, context)
    assert facts["jobs_entries"] == [], f"{context}; {facts['jobs_entries']!r}"


def _expected_models() -> list[ExpectedModel]:
    return [_expected_model(repository) for repository in REPOSITORIES]


def _expected_model(repository: Repository) -> ExpectedModel:
    return ExpectedModel(
        dir_name=repository["dir_name"],
        files=[{"path": repository["known_file"], "size": repository["known_size"]}],
    )


def _assert_archive_root(facts: VolumeFacts, expected: list[ExpectedModel]) -> None:
    names = [entry["path"] for entry in facts["models_root"]]
    assert sorted(names) == sorted(model["dir_name"] for model in expected), names
    assert all(entry["kind"] == "directory" for entry in facts["models_root"]), facts["models_root"]


def _model_fact(facts: VolumeFacts, dir_name: str) -> ModelFact:
    matches = [model for model in facts["models"] if model["dir_name"] == dir_name]
    assert len(matches) == 1, f"model {dir_name!r}: {facts['models']!r}"
    return matches[0]


def _assert_model_contract(
    model: ModelFact, expected: ExpectedModel, expected_count: int, context: str
) -> None:
    manifest = _manifest(model, context)
    assert manifest.get("state") == "complete", f"{context}; {manifest!r}"
    revision = manifest.get("revision")
    assert isinstance(revision, str) and len(revision) == 40, f"{context}; {revision!r}"
    assert all(character in "0123456789abcdef" for character in revision)

    files = _manifest_files(model, context)
    assert len(files) == expected_count, f"{context}; {files!r}"
    for file in files:
        assert _string(file, "path"), f"{context}; {file!r}"
    known = {file["path"]: file["size"] for file in expected["files"]}
    sizes = {_string(file, "path"): _integer(file, "size") for file in files}
    for path, size in known.items():
        assert sizes.get(path) == size, f"{context}; {sizes!r}; expected {path}={size}"

    entries = {entry["path"]: entry for entry in model["entries"]}
    listed = set(sizes)
    for file in files:
        path = _string(file, "path")
        size = _integer(file, "size")
        sha256 = _string(file, "sha256")
        entry = entries.get(path)
        assert entry is not None, f"{context}; missing {path!r}: {model['entries']!r}"
        assert entry["kind"] == "file", f"{context}; {entry!r}"
        assert entry["size"] == size, f"{context}; {entry!r}; manifest {file!r}"
        assert entry["sha256"] == sha256, f"{context}; {entry!r}; manifest {file!r}"

    assert _integer(manifest, "total_size") == sum(sizes.values()), f"{context}; {manifest!r}"
    assert model["links"] == [], f"{context}; {model['links']!r}"
    _assert_no_unlisted_entries(model, listed, context)
    expected_facts = {entry["path"]: entry for entry in model["expected_files"]}
    assert set(expected_facts) == set(known), f"{context}; {model['expected_files']!r}"
    for path, size in known.items():
        entry = expected_facts[path]
        assert entry["size"] == size, f"{context}; {entry!r}"


def _assert_no_unlisted_entries(model: ModelFact, listed: set[str], context: str) -> None:
    ancestors = set[str]()
    for path in listed:
        parts = PurePosixPath(path).parts[:-1]
        for index in range(1, len(parts) + 1):
            ancestors.add("/".join(parts[:index]))

    for entry in model["all_entries"]:
        path = entry["path"]
        if path == MANIFEST_NAME:
            continue
        if (
            path == ".cache"
            or path == ".cache/huggingface"
            or path.startswith(".cache/huggingface/")
        ):
            continue
        if entry["kind"] == "directory" and path in ancestors:
            continue
        if entry["kind"] == "file" and path in listed:
            continue
        raise AssertionError(f"{context}; unlisted entry: {entry!r}; listed: {sorted(listed)}")


def _assert_ownership(facts: VolumeFacts, context: str) -> None:
    for model in facts["models"]:
        _assert_owned(model["directory"], model["dir_name"], context)
        for entry in model["all_entries"]:
            _assert_owned(entry, f"{model['dir_name']}/{entry['path']}", context)
    for entry in facts["config_entries"]:
        _assert_owned(entry, f"/config/{entry['path']}", context)


def _assert_owned(entry: EntryFact, path: str, context: str) -> None:
    kind = entry["kind"]
    assert entry["uid"] == PUID, f"{context}; {path}: {entry!r}"
    assert entry["gid"] == PGID, f"{context}; {path}: {entry!r}"
    if kind == "file":
        expected = FILE_MODE
    elif kind == "directory":
        expected = "0700" if path in PRIVATE_DIRECTORIES else DIRECTORY_MODE
    else:
        raise AssertionError(f"{context}; {path}: unexpected entry {entry!r}")
    assert entry["mode"] == expected, f"{context}; {path}: {entry!r}"


def _manifest(model: ModelFact, context: str) -> dict[str, object]:
    fact = model["manifest"]
    assert fact["readable"], f"{context}; {fact!r}"
    data = fact["data"]
    assert isinstance(data, dict), f"{context}; {fact!r}"
    return data


def _manifest_files(model: ModelFact, context: str) -> list[dict[str, object]]:
    files = _manifest(model, context).get("files")
    assert isinstance(files, list), f"{context}; {model['manifest']!r}"
    return [_object(file) for file in files]


def _manifest_is_complete(facts: VolumeFacts, dir_name: str) -> bool:
    matches = [model for model in facts["models"] if model["dir_name"] == dir_name]
    if len(matches) != 1:
        return False
    manifest = matches[0]["manifest"]
    data = manifest["data"]
    return manifest["readable"] and isinstance(data, dict) and data.get("state") == "complete"


def _all_files_downloaded(state: JsonFact | None) -> bool:
    if state is None or not state["readable"]:
        return False
    data = state["data"]
    if not isinstance(data, dict):
        return False
    selected = data.get("selected_files")
    if not isinstance(selected, list) or not selected:
        return False
    for entry in selected:
        if not isinstance(entry, dict):
            return False
        if entry.get("status") not in {"downloaded", "done"}:
            return False
    return True


def _object(value: object) -> dict[str, object]:
    assert isinstance(value, dict), value
    return value


def _string(data: dict[str, object], key: str) -> str:
    value = data.get(key)
    assert isinstance(value, str), f"{key}: {value!r}"
    return value


def _integer(data: dict[str, object], key: str) -> int:
    value = data.get(key)
    assert isinstance(value, int), f"{key}: {value!r}"
    return value
