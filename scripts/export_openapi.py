"""Export the backend's OpenAPI schema for the generated frontend client.

``backend/openapi.json`` is what ``make client`` feeds to ``openapi-typescript``
(through the npm script ``gen:api``) to produce ``frontend/src/api/schema.d.ts``.
The document comes from ``create_app()`` — the same application the container
serves — so the generated client can never drift from the routes the backend
really mounts.

The export is deterministic and offline: the document is serialized with sorted
keys and a trailing newline, and every path the application knows points into a
temporary directory that dies with the call, so running it touches neither
``/models`` nor ``/config`` and creates nothing. Run it from the repository
root with the venv's Python:

    .venv/bin/python scripts/export_openapi.py
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from hugging_raid.main import create_app
from hugging_raid.settings import Settings

#: Where the schema lands. ``make client`` reads it from here.
OUTPUT: Path = Path(__file__).resolve().parents[1] / "backend" / "openapi.json"


def schema_json() -> str:
    """Build the application and return its OpenAPI document as stable JSON."""
    with tempfile.TemporaryDirectory(prefix="hugging-raid-openapi-") as temporary:
        # The export must never touch the real /models or /config, so every
        # path the application knows points into a directory that dies with
        # this call. Nothing is created: building the app does no I/O.
        root = Path(temporary)
        settings = Settings(
            static_dir=root / "static",
            models_root=root / "models",
            config_dir=root / "config",
            hf_home=root / "hf",
        )
        document: dict[str, Any] = create_app(settings).openapi()
    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def main() -> None:
    """Write the OpenAPI document to ``backend/openapi.json``."""
    OUTPUT.write_text(schema_json(), encoding="utf-8")


if __name__ == "__main__":
    main()
