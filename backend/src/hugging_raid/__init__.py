"""hugging-raid: an archival copy of Hugging Face models on local disk, with a small web UI."""

from importlib.metadata import PackageNotFoundError, version

try:
    # pyproject.toml is the only place the version is written.
    __version__ = version("hugging-raid")
except PackageNotFoundError:  # pragma: no cover - a source tree that was never installed
    __version__ = "0.0.0+unknown"

__all__ = ["__version__"]
