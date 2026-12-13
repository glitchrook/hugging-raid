"""Repository ids become directory names, and job state survives a write."""

import json
from pathlib import Path

import pytest

from hugging_raid.archive.manifest import HubBlock, UpstreamFile
from hugging_raid.archive.paths import InvalidRepoId, model_dir_name, validate_repo_id
from hugging_raid.jobs.state import (
    HashCacheEntry,
    JobState,
    new_job_state,
    read_job_state,
    state_path,
    write_job_state,
)


class TestRepoIds:
    def test_the_slash_becomes_a_double_dash(self) -> None:
        assert model_dir_name("org/model-name") == "org--model-name"

    def test_the_mapping_is_not_injective_and_that_is_accepted(self) -> None:
        # Both are valid repository ids and both map to the same directory name.
        # Whoever creates a model directory must refuse a name that already
        # belongs to a different repo_id; reading back goes through the manifest.
        assert model_dir_name("a/b--c") == model_dir_name("a--b/c") == "a--b--c"

    @pytest.mark.parametrize(
        "bad",
        [
            "",
            "plainname",
            "org/name/extra",
            "/leading",
            "trailing/",
            "o r g/model",
            "org/mo del",
            "org/.hidden-start",
            ".org/model",
            "-org/model",
            "org/../model",
        ],
    )
    def test_invalid_ids_are_refused(self, bad: str) -> None:
        with pytest.raises(InvalidRepoId):
            validate_repo_id(bad)

    def test_a_dot_part_would_make_a_dot_directory_and_is_refused(self) -> None:
        # AGENTS.md rule 9: scans ignore dot-directories, so a model directory
        # that starts with a dot would be invisible to the library.
        with pytest.raises(InvalidRepoId):
            model_dir_name(".org/model")

    @pytest.mark.parametrize(
        ("good", "expected"),
        [
            ("org/model", "org--model"),
            ("user123/name_1.2-3", "user123--name_1.2-3"),
            ("mlx-community/Qwen2.5-7B-4bit", "mlx-community--Qwen2.5-7B-4bit"),
        ],
    )
    def test_valid_ids(self, good: str, expected: str) -> None:
        assert model_dir_name(good) == expected


class TestJobState:
    def _upstream(self) -> list[UpstreamFile]:
        return [
            UpstreamFile(path="README.md", size=120),
            UpstreamFile(path="model-q4_k_m.gguf", size=4096),
        ]

    def _state(self, selected: list[str] | None = None) -> JobState:
        return new_job_state(
            repo_id="org/model",
            requested_revision="main",
            revision="c" * 40,
            upstream=self._upstream(),
            hub=HubBlock(license="mit"),
            selected=selected,
        )

    def test_a_new_job_selects_every_file_by_default(self) -> None:
        state = self._state()
        assert [file.path for file in state.selected_files] == ["README.md", "model-q4_k_m.gguf"]
        assert all(file.status == "pending" for file in state.selected_files)

    def test_a_selection_is_kept_and_the_rest_stays_upstream(self) -> None:
        state = self._state(selected=["model-q4_k_m.gguf"])
        assert [file.path for file in state.selected_files] == ["model-q4_k_m.gguf"]
        assert len(state.upstream_files) == 2

    def test_a_selection_naming_an_unknown_file_is_refused(self) -> None:
        with pytest.raises(ValueError, match="not in the repository"):
            self._state(selected=["no-such-file.bin"])

    def test_state_survives_a_write_and_a_read(self, tmp_path: Path) -> None:
        state = self._state()
        state.hashes["model-q4_k_m.gguf"] = HashCacheEntry(
            size=4096, mtime_ns=12345, sha256="d" * 64
        )
        state.status = "in_progress"

        path = write_job_state(tmp_path, state)
        assert path == state_path(tmp_path, "org/model")

        back = read_job_state(path)
        assert back is not None
        assert back.repo_id == state.repo_id
        assert back.hashes["model-q4_k_m.gguf"].sha256 == "d" * 64
        assert back.hashes["model-q4_k_m.gguf"].mtime_ns == 12345

    def test_a_corrupt_state_is_absent(self, tmp_path: Path) -> None:
        state = self._state()
        path = write_job_state(tmp_path, state)
        path.write_text(json.dumps({"schema_version": 1, "garbage": True}), encoding="utf-8")

        assert read_job_state(path) is None

    def test_a_truncated_state_is_absent(self, tmp_path: Path) -> None:
        state = self._state()
        path = write_job_state(tmp_path, state)
        raw = path.read_bytes()
        path.write_bytes(raw[: len(raw) // 2])

        assert read_job_state(path) is None
