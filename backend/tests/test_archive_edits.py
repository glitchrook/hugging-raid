"""The owner's edits file: one JSON file per model, outside the archive (D26).

Everything here is the storage half: the atomic write, unreadable-means-none,
and the path guard that keeps a separator or ``..`` away from the file system.
How the edits change what the API answers is in ``test_api_model_edits.py``.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

import pytest

from hugging_raid.archive.edits import (
    UserEdits,
    delete_edits,
    edits_path,
    read_edits,
    write_edits,
)
from hugging_raid.archive.paths import InvalidModelDirName

NAME = "org--model"
LOGGER = "hugging_raid.archive.edits"


def test_a_round_trip_reads_back_what_was_written(tmp_path: Path) -> None:
    config = tmp_path / "config"
    edits = UserEdits(
        format=["safetensors"],
        quantization=["bf16"],
        runtime=["transformers"],
        license="apache-2.0",
        parameter_count=12,
        tags=["text-generation"],
    )

    write_edits(config, NAME, edits)

    assert edits_path(config, NAME) == config / "edits" / f"{NAME}.json"
    assert read_edits(config, NAME) == edits
    raw = edits_path(config, NAME).read_text(encoding="utf-8")
    assert '"license": "apache-2.0"' in raw
    assert "quantization" in raw


def test_edited_fields_are_none_only_and_in_the_canonical_order() -> None:
    edits = UserEdits(tags=["one"], license="mit", format=["gguf"])

    assert edits.edited_fields() == ["format", "license", "tags"]

    everything = UserEdits(
        format=[], quantization=[], runtime=[], license="", parameter_count=0, tags=[]
    )
    assert everything.edited_fields() == [
        "format",
        "quantization",
        "runtime",
        "license",
        "parameter_count",
        "tags",
    ]
    assert UserEdits().edited_fields() == []


def test_a_missing_file_is_no_edits_and_no_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = tmp_path / "config"

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert read_edits(config, NAME) is None  # no edits directory at all
        config.mkdir()
        assert read_edits(config, NAME) is None  # no file

    assert caplog.records == []


def test_a_corrupt_or_half_written_file_is_tolerated_as_no_edits(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = tmp_path / "config"
    directory = config / "edits"
    directory.mkdir(parents=True)
    path = directory / f"{NAME}.json"

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        path.write_text('{"format": ["gguf"', encoding="utf-8")  # a crash halfway
        assert read_edits(config, NAME) is None
        path.write_text("not json at all", encoding="utf-8")
        assert read_edits(config, NAME) is None
        path.write_text('{"format": 5}', encoding="utf-8")  # not our schema
        assert read_edits(config, NAME) is None
        path.unlink()
        path.mkdir()  # not a file at all
        assert read_edits(config, NAME) is None

    assert len(caplog.records) == 4
    assert all(record.levelno == logging.WARNING for record in caplog.records)


def test_no_field_set_writes_no_file_and_removes_one(tmp_path: Path) -> None:
    config = tmp_path / "config"
    write_edits(config, NAME, UserEdits(format=["gguf"]))
    assert edits_path(config, NAME).is_file()

    write_edits(config, NAME, UserEdits())

    assert not edits_path(config, NAME).exists()
    # Writing nothing into a fresh config writes nothing at all.
    other = tmp_path / "other-config"
    write_edits(other, NAME, UserEdits())
    assert not (other / "edits").exists()


def test_delete_edits_is_idempotent(tmp_path: Path) -> None:
    config = tmp_path / "config"
    write_edits(config, NAME, UserEdits(format=["gguf"]))

    delete_edits(config, NAME)
    delete_edits(config, NAME)  # and once more, with no file there

    assert not edits_path(config, NAME).exists()


def test_the_write_leaves_no_temporary_file_behind(tmp_path: Path) -> None:
    config = tmp_path / "config"

    write_edits(config, NAME, UserEdits(format=["gguf"], license="apache-2.0"))

    assert [entry.name for entry in (config / "edits").iterdir()] == [f"{NAME}.json"]


def test_a_reader_never_sees_a_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"
    seen: list[UserEdits | None] = []
    real_replace = os.replace

    def replace_after_one_read(source: Any, destination: Any, *_: Any, **__: Any) -> None:
        seen.append(read_edits(config, NAME))
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", replace_after_one_read)
    write_edits(config, NAME, UserEdits(format=["gguf"], license="apache-2.0"))

    # The only file on disk while the write runs is the temporary one, so the
    # reader still answers "no edits" rather than half a payload.
    assert seen == [None]
    assert read_edits(config, NAME) == UserEdits(format=["gguf"], license="apache-2.0")


def test_a_failed_write_leaves_no_file_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"

    def broken_replace(*_: Any, **__: Any) -> None:
        raise OSError("the disk went away")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError):
        write_edits(config, NAME, UserEdits(format=["gguf"]))

    assert list((config / "edits").iterdir()) == []


@pytest.mark.parametrize("name", ["../evil", "a/b", "..", ".hidden"])
def test_an_unsafe_name_never_reaches_the_filesystem(tmp_path: Path, name: str) -> None:
    config = tmp_path / "config"
    edits = UserEdits(format=["gguf"])

    with pytest.raises(InvalidModelDirName):
        read_edits(config, name)
    with pytest.raises(InvalidModelDirName):
        write_edits(config, name, edits)
    with pytest.raises(InvalidModelDirName):
        delete_edits(config, name)

    assert list(tmp_path.iterdir()) == []
