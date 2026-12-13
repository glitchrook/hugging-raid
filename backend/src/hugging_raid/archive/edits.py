"""The owner's edits of a model's §4 fields, stored outside the archive (D26).

One plain JSON file per model, ``<config>/edits/<dir_name>.json``, written
like the manifest: a temporary file in the same directory, flushed, then
renamed. Nothing here ever writes under the archive root (hard rules 2 and 4),
and a directory copied elsewhere deliberately does not carry the edits with
it. The labels themselves stay derived (D7); this file only overrides what a
read shows.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Final, Literal

from pydantic import BaseModel

from hugging_raid.archive.paths import validate_model_dir_name

# The configured logger (``logging_setup.configure_logging``) owns the output;
# a module logger only names the lines it contributes.
logger = logging.getLogger(__name__)

EditedField = Literal["format", "quantization", "runtime", "license", "parameter_count", "tags"]

#: The fields of ``UserEdits`` in the ``EditedField`` order, so ``edited_fields``
#: is stable whatever the storage order becomes.
EDIT_FIELDS: Final[tuple[EditedField, ...]] = (
    "format",
    "quantization",
    "runtime",
    "license",
    "parameter_count",
    "tags",
)

#: Where every edits file lives: under the config directory, never under /models.
EDITS_DIRECTORY: Final = "edits"
EDITS_SUFFIX: Final = ".json"


class UserEdits(BaseModel):
    """What the owner says a model's §4 fields are.

    ``None`` means "not edited", so the derived or captured value is shown.
    An explicit empty list means "show as unknown".
    """

    format: list[str] | None = None
    quantization: list[str] | None = None
    runtime: list[str] | None = None
    license: str | None = None
    parameter_count: int | None = None
    tags: list[str] | None = None

    def edited_fields(self) -> list[EditedField]:
        """The fields that are not ``None``, in the ``EditedField`` order."""
        return [field for field in EDIT_FIELDS if getattr(self, field) is not None]


def edits_dir(config_dir: Path) -> Path:
    """The directory every edits file lives in."""
    return config_dir / EDITS_DIRECTORY


def edits_path(config_dir: Path, dir_name: str) -> Path:
    """Where the edits of the model called *dir_name* live."""
    return edits_dir(config_dir) / (validate_model_dir_name(dir_name) + EDITS_SUFFIX)


def read_edits(config_dir: Path, dir_name: str) -> UserEdits | None:
    """The edits of one model, or None when there are none this app can trust.

    A missing file is silence. A file that cannot be read, is not JSON, or
    does not satisfy ``UserEdits`` is one warning and then "no edits", the
    same unreadable-means-absent rule the manifest follows.
    """
    safe = validate_model_dir_name(dir_name)
    path = edits_dir(config_dir) / (safe + EDITS_SUFFIX)
    if path.is_symlink():
        # A link is not this app's own edits file; never read through it.
        logger.warning("the edits file of %s is a symlink and is treated as absent", safe)
        return None
    if not path.exists():
        return None  # no edits: silence, not a warning
    try:
        raw = path.read_text(encoding="utf-8")
        edits = UserEdits.model_validate(json.loads(raw))
    except (OSError, ValueError) as exc:
        # A truncated or corrupt file never takes the library down with it.
        logger.warning(
            "the edits file of %s cannot be read and is treated as absent: %s", safe, exc
        )
        return None
    return edits


def write_edits(config_dir: Path, dir_name: str, edits: UserEdits) -> None:
    """Write *edits* atomically, or remove the file when nothing is edited.

    The temporary file sits in the same directory as the final name, so the
    rename is atomic on one file system and a crash leaves either the old
    edits or the new ones, never a half-written file.
    """
    safe = validate_model_dir_name(dir_name)
    if not edits.edited_fields():
        delete_edits(config_dir, safe)
        return
    directory = edits_dir(config_dir)
    directory.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(edits.model_dump(mode="json", exclude_none=True), indent=2)
    destination = directory / (safe + EDITS_SUFFIX)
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


def delete_edits(config_dir: Path, dir_name: str) -> None:
    """Remove one model's edits file; a missing one is not an error."""
    safe = validate_model_dir_name(dir_name)
    (edits_dir(config_dir) / (safe + EDITS_SUFFIX)).unlink(missing_ok=True)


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
