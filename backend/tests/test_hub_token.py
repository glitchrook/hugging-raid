"""The environment-only Hub token (D12) and the removed settings routes.

The token itself is read by `huggingface_hub` from `HF_TOKEN`; this app holds
no copy of it. What is left to prove: it never reaches a log line, the old
routes are gone, and nothing writes a token file.

The archive round trip replays a recorded Hub response, so it proves the whole
pipeline without the network. Every token-shaped string here is built in code.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from hugging_raid.hub.client import RealHubClient
from hugging_raid.logging_setup import REDACTED, configure_logging
from hugging_raid.main import create_app
from hugging_raid.settings import Settings
from tests.fixtures.fake_hub import FakeHubClient, InstantSleeper, fake_disk_usage
from tests.test_api_models import FREE, TWO_FILES, error_body, make_app, wait_until
from tests.test_hub_client import REPO_ID, FakeApi, _recorded


def a_token(suffix: str = "1") -> str:
    """A token-shaped string, built in code, with no underscore inside."""
    return "hf_" + (suffix + "a1b2c3d4e5") * 3


@pytest.fixture(autouse=True)
def no_environment_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests decide the token environment themselves."""
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGING_FACE_HUB_TOKEN", raising=False)


@pytest.fixture
def restore_root_logging() -> Iterator[None]:
    """Put the root logger back after a test configures it."""
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    try:
        yield
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


def test_a_token_never_reaches_a_log_line(
    restore_root_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    token = a_token("4")
    configure_logging()

    logging.getLogger("hugging_raid.demo").info("token %s", token)

    stderr = capfd.readouterr().err
    assert token not in stderr
    assert f"token {REDACTED}" in stderr


def test_the_token_routes_are_gone(tmp_path: Path) -> None:
    app = make_app(tmp_path, FakeHubClient(files=TWO_FILES))

    assert "/api/settings/token" not in app.openapi()["paths"]
    with TestClient(app) as client:
        responses = (
            client.get("/api/settings/token"),
            client.put("/api/settings/token", json={"token": a_token("5")}),
            client.delete("/api/settings/token"),
        )

    # Nothing is saved and nothing is told: every answer is an error envelope.
    # A mutating call on a path no route owns is the catch-all's 405 (D18).
    for response in responses:
        assert response.status_code >= 400
        assert response.headers["content-type"].startswith("application/json")
        error_body(response)


def test_a_full_archive_round_trip_leaves_no_token_file(tmp_path: Path) -> None:
    settings = Settings(
        models_root=tmp_path / "models",
        config_dir=tmp_path / "config",
        hf_home=tmp_path / "hf",
        static_dir=tmp_path / "static",
        log_level="WARNING",
    )
    settings.hf_home.mkdir()
    info = _recorded("model_info_blobs_minimal.json")
    assert info.siblings is not None
    for sibling in info.siblings:
        sibling.size = len(b"model-bytes")
    api = FakeApi(info=info, file_bytes=b"model-bytes")
    hub_client = RealHubClient(settings.hf_home, api_factory=lambda: api)
    app: FastAPI = create_app(
        settings,
        hub_client=hub_client,
        sleeper=InstantSleeper(),
        disk_usage=fake_disk_usage(FREE),
    )

    with TestClient(app) as client:
        started = client.post("/api/models", json={"repo_id": REPO_ID})
        assert started.status_code == 202
        dir_name = started.json()["dir_name"]
        wait_until(lambda: client.get(f"/api/models/{dir_name}").json()["state"] == "complete")

    assert (settings.hf_home / "token").exists() is False
