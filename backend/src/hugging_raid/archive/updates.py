"""The result of one upstream check, stored outside the archive (D28).

One plain JSON file per model, ``<config>/updates/<dir_name>.json``, written
like the manifest and the edits: a temporary file in the same directory,
flushed, then renamed. Nothing here ever writes under the archive root (hard
rules 2 and 4), and a directory copied elsewhere deliberately does not carry
the check results with it. A failure keeps the previous answer (M5): the
caller passes the previous record's facts on when the Hub could not be asked.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel, field_validator

from hugging_raid.archive.paths import validate_model_dir_name

# The configured logger (``logging_setup.configure_logging``) owns the output;
# a module logger only names the lines it contributes.
logger = logging.getLogger(__name__)

UpdateStatus = Literal["current", "update_available", "gone", "rate_limited", "unreachable"]

#: Where every update record lives: under the config directory, never /models.
UPDATES_DIRECTORY: Final = "updates"
UPDATES_SUFFIX: Final = ".json"


def now_utc_z() -> str:
    """A UTC timestamp as ISO 8601 with a ``Z``, the record's own rendering."""
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class UpdateRecord(BaseModel):
    """What one check found about one model's upstream (MILESTONES.md §4).

    ``status`` says what the check concluded; the four facts after it are the
    previous answer's whenever a failure kept it (D28). ``error`` is a short
    machine-readable reason, never a Hub sentence, so a token the Hub echoed
    cannot reach the API through it.
    """

    status: UpdateStatus
    #: ISO 8601 with a ``Z``, UTC, millisecond precision.
    checked_at: str
    requested_revision: str
    upstream_revision: str | None = None
    downloads: int | None = None
    likes: int | None = None
    created_at: str | None = None
    last_modified: str | None = None
    error: str | None = None

    @field_validator("checked_at")
    @classmethod
    def _checked_at_is_a_timestamp(cls, value: str) -> str:
        try:
            datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("checked_at must be ISO 8601") from exc
        return value


def updates_dir(config_dir: Path) -> Path:
    """The directory every update record lives in."""
    return config_dir / UPDATES_DIRECTORY


def updates_path(config_dir: Path, dir_name: str) -> Path:
    """Where the update record of the model called *dir_name* lives."""
    return updates_dir(config_dir) / (validate_model_dir_name(dir_name) + UPDATES_SUFFIX)


def read_update(config_dir: Path, dir_name: str) -> UpdateRecord | None:
    """The update record of one model, or None when there is none this app trusts.

    A missing file is silence. A file that cannot be read, is not JSON, or
    does not satisfy ``UpdateRecord`` is one warning and then "no record", the
    same unreadable-means-absent rule the manifest and the edits follow. A
    symlink is never read through (rule 1).
    """
    safe = validate_model_dir_name(dir_name)
    path = updates_dir(config_dir) / (safe + UPDATES_SUFFIX)
    try:
        if path.is_symlink():
            # A link is not this app's own record; never read through it.
            logger.warning("the update record of %s is a symlink and is treated as absent", safe)
            return None
        if not path.exists():
            return None  # never checked: silence, not a warning
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        # An unreadable record, or a record directory this app cannot even
        # look into, never takes the library down with it.
        logger.warning(
            "the update record of %s cannot be read and is treated as absent: %s", safe, exc
        )
        return None
    try:
        record = UpdateRecord.model_validate(json.loads(raw))
    except ValueError as exc:
        # A truncated or corrupt record is one warning, then no record.
        logger.warning(
            "the update record of %s cannot be read and is treated as absent: %s", safe, exc
        )
        return None
    return record


def write_update(config_dir: Path, dir_name: str, record: UpdateRecord) -> None:
    """Write *record* atomically: temporary file, flush, rename.

    The temporary file sits in the same directory as the final name, so the
    rename is atomic on one file system and a crash leaves either the old
    record or the new one, never a half-written file.
    """
    safe = validate_model_dir_name(dir_name)
    directory = updates_dir(config_dir)
    directory.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(record.model_dump(mode="json"), indent=2)
    destination = directory / (safe + UPDATES_SUFFIX)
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
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.replace(temporary, destination)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
    _fsync_directory(directory)


def delete_update(config_dir: Path, dir_name: str) -> None:
    """Remove one model's update record; a missing one is not an error."""
    safe = validate_model_dir_name(dir_name)
    (updates_dir(config_dir) / (safe + UPDATES_SUFFIX)).unlink(missing_ok=True)


def _fsync_directory(directory: Path) -> None:
    """Persist the rename itself. Failure is ignored, as for the manifest."""
    try:
        descriptor = os.open(directory, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        pass
    finally:
        os.close(descriptor)
