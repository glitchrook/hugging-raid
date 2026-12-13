"""Reading the few repository files the classifier may look at."""

from __future__ import annotations

from pathlib import Path
from typing import Final

from hugging_raid.classify.classifier import KNOWN_FILES, ReadFile

#: How much of one small repository file is read for the classifier
#: (MILESTONES.md §4): the same cap the classifier's contract describes.
REPOSITORY_FILE_LIMIT: Final = 1024 * 1024


def repository_file_reader(model_dir: Path) -> ReadFile:
    """Read one of the classifier's known repository files from *model_dir*.

    Repository content is untrusted data (rule 8): only the three names the
    classifier may ask for are ever opened, never through a symlink, and never
    beyond 1 MiB. Anything wrong is a signal absent, never an error.
    """

    def read(name: str) -> str | None:
        if name not in KNOWN_FILES:
            return None
        path = model_dir / name
        try:
            if path.is_symlink() or not path.is_file():
                return None
            with path.open("rb") as stream:
                data = stream.read(REPOSITORY_FILE_LIMIT + 1)
        except OSError:
            return None
        if len(data) > REPOSITORY_FILE_LIMIT:
            return None
        try:
            return data.decode("utf-8")
        except UnicodeDecodeError:
            return None

    return read
