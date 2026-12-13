"""Environment configuration of the application.

Every field is read from an environment variable with the ``HFRAID_`` prefix
(for example ``HFRAID_STATIC_DIR``) when a ``Settings`` object is built. The
container sets them; tests build a ``Settings`` directly or monkeypatch the
environment. Only settings the code actually uses live here.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

LogLevel = Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
AccessLogMode = Literal["quiet", "full"]


def _default_hf_home() -> Path:
    """`HFRAID_HF_HOME` wins; otherwise the container's `HF_HOME`; otherwise /config/hf (D12)."""
    return Path(os.environ.get("HF_HOME", "/config/hf"))


class Settings(BaseSettings):
    """The settings the application runs with in this process."""

    model_config = SettingsConfigDict(env_prefix="HFRAID_")

    # Where the built frontend lives. The Dockerfile copies it to /app/frontend.
    static_dir: Path = Path("/app/frontend")
    # The level of the one application logger.
    log_level: LogLevel = "INFO"
    # How much uvicorn's access log says: the default drops successful static
    # files and successful API polls; ``full`` logs every access line.
    access_log: AccessLogMode = "quiet"
    # The archive root and the app data directory (MILESTONES.md §3).
    models_root: Path = Path("/models")
    config_dir: Path = Path("/config")
    # HF_HOME for the library: where its Xet scratch lives. The token itself
    # comes from HF_TOKEN and is never written to disk (D12).
    # Applied before the first import of huggingface_hub, which freezes it at import time.
    hf_home: Path = Field(default_factory=_default_hf_home)
    # How often, in hours, to check every complete archive for a newer
    # upstream revision (D28). 0, the default, disables the periodic check;
    # the owner can always ask for one through the API.
    update_check_hours: float = Field(default=0, ge=0)
    # How many files of one job download at once (MILESTONES.md, D5, amended
    # 2026-12-09). Each file is still one ``hf_hub_download`` call; this is what
    # the Hub's own command line calls ``--max-workers``.
    download_workers: int = Field(default=4, ge=1)

    @field_validator("log_level", mode="before")
    @classmethod
    def _accept_any_case(cls, value: object) -> object:
        """Let the environment write ``debug`` as well as ``DEBUG``."""
        return value.upper() if isinstance(value, str) else value

    @field_validator("access_log", mode="before")
    @classmethod
    def _accept_any_access_case(cls, value: object) -> object:
        """Let the environment write ``quiet`` as well as ``QUIET``."""
        return value.lower() if isinstance(value, str) else value
