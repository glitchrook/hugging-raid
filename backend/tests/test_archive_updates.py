"""The update record: one JSON file per model, outside the archive (D28).

Everything here is the storage half: the atomic write, the unreadable-
means-none rule, and the path guard. How a check produces a record, and how
the API answers with it, are in ``test_worker_updates.py`` and
``test_api_updates.py``.
"""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from hugging_raid.archive.paths import InvalidModelDirName
from hugging_raid.archive.updates import (
    UpdateRecord,
    delete_update,
    now_utc_z,
    read_update,
    updates_path,
    write_update,
)

NAME = "org--model"
LOGGER = "hugging_raid.archive.updates"


def _record(**overrides: Any) -> UpdateRecord:
    """A valid record, with any field overridden."""
    payload: dict[str, Any] = {
        "status": "current",
        "checked_at": "2026-12-05T12:00:00.000Z",
        "requested_revision": "main",
        "upstream_revision": "1" * 40,
        "downloads": 12,
        "likes": 3,
        "last_modified": "2026-11-01T10:00:00.000Z",
        "error": None,
    }
    payload.update(overrides)
    return UpdateRecord(**payload)


def test_a_round_trip_reads_back_what_was_written(tmp_path: Path) -> None:
    config = tmp_path / "config"
    record = _record()

    write_update(config, NAME, record)

    assert updates_path(config, NAME) == config / "updates" / f"{NAME}.json"
    assert read_update(config, NAME) == record
    raw = updates_path(config, NAME).read_text(encoding="utf-8")
    assert '"status": "current"' in raw
    assert '"upstream_revision"' in raw


def test_now_utc_z_renders_milliseconds_and_a_zulu_suffix() -> None:
    before = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    stamp = now_utc_z()
    after = datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")

    assert stamp.endswith("Z")
    assert len(stamp) == len(before)
    assert before <= stamp <= after


def test_a_bad_timestamp_or_status_is_not_our_schema(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        _record(checked_at="not a timestamp")
    with pytest.raises(ValueError):
        _record(status="broken")


def test_a_missing_file_is_no_record_and_no_warning(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = tmp_path / "config"

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert read_update(config, NAME) is None  # no updates directory at all
        config.mkdir()
        assert read_update(config, NAME) is None  # no file

    assert caplog.records == []


def test_a_corrupt_or_half_written_file_is_tolerated_as_no_record(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = tmp_path / "config"
    directory = config / "updates"
    directory.mkdir(parents=True)
    path = directory / f"{NAME}.json"

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        path.write_text('{"status": "cur', encoding="utf-8")  # a crash halfway
        assert read_update(config, NAME) is None
        path.write_text("not json at all", encoding="utf-8")
        assert read_update(config, NAME) is None
        path.write_text('{"status": "broken"}', encoding="utf-8")  # not our schema
        assert read_update(config, NAME) is None
        path.write_text("[]", encoding="utf-8")  # not an object
        assert read_update(config, NAME) is None
        path.unlink()
        path.mkdir()  # not a file at all
        assert read_update(config, NAME) is None

    assert len(caplog.records) == 5
    assert all(record.levelno == logging.WARNING for record in caplog.records)


def test_a_symlinked_record_is_never_followed(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    config = tmp_path / "config"
    real = tmp_path / "elsewhere.json"
    real.write_text(_record().model_dump_json(), encoding="utf-8")
    directory = config / "updates"
    directory.mkdir(parents=True)
    (directory / f"{NAME}.json").symlink_to(real)

    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert read_update(config, NAME) is None

    assert len(caplog.records) == 1
    assert "symlink" in caplog.records[0].getMessage()
    assert real.exists()  # the target was never touched


def test_the_write_leaves_no_temporary_file_behind(tmp_path: Path) -> None:
    config = tmp_path / "config"

    write_update(config, NAME, _record())
    write_update(config, NAME, _record(status="update_available"))

    assert [entry.name for entry in (config / "updates").iterdir()] == [f"{NAME}.json"]


def test_a_reader_never_sees_a_partial_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"
    seen: list[UpdateRecord | None] = []
    real_replace = os.replace

    def replace_after_one_read(source: Any, destination: Any, *_: Any, **__: Any) -> None:
        seen.append(read_update(config, NAME))
        real_replace(source, destination)

    monkeypatch.setattr(os, "replace", replace_after_one_read)
    write_update(config, NAME, _record())

    # The only file on disk while the write runs is the temporary one, so the
    # reader still answers "no record" rather than half a payload.
    assert seen == [None]
    assert read_update(config, NAME) == _record()


def test_a_failed_write_leaves_no_file_behind(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"

    def broken_replace(*_: Any, **__: Any) -> None:
        raise OSError("the disk went away")

    monkeypatch.setattr(os, "replace", broken_replace)
    with pytest.raises(OSError):
        write_update(config, NAME, _record())

    assert list((config / "updates").iterdir()) == []


def test_delete_update_is_idempotent(tmp_path: Path) -> None:
    config = tmp_path / "config"
    write_update(config, NAME, _record())

    delete_update(config, NAME)
    delete_update(config, NAME)  # and once more, with no file there

    assert not updates_path(config, NAME).exists()


@pytest.mark.parametrize("name", ["../evil", "a/b", "..", ".hidden"])
def test_an_unsafe_name_never_reaches_the_filesystem(tmp_path: Path, name: str) -> None:
    config = tmp_path / "config"

    with pytest.raises(InvalidModelDirName):
        read_update(config, name)
    with pytest.raises(InvalidModelDirName):
        write_update(config, name, _record())
    with pytest.raises(InvalidModelDirName):
        delete_update(config, name)
    with pytest.raises(InvalidModelDirName):
        updates_path(config, name)

    assert list(tmp_path.iterdir()) == []
