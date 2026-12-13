"""Settings corners: a relative static directory, and a clear refusal."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from hugging_raid.main import create_app
from hugging_raid.settings import Settings


def test_a_relative_static_dir_works_from_the_process_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    build = tmp_path / "rel-dist"
    build.mkdir()
    (build / "index.html").write_text("<html>relative</html>", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HFRAID_STATIC_DIR", "rel-dist")

    settings = Settings()
    assert settings.static_dir == Path("rel-dist")
    assert TestClient(create_app(settings)).get("/").text == "<html>relative</html>"


def test_the_environment_wins_over_the_field_default(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HFRAID_STATIC_DIR", str(tmp_path))

    assert Settings().static_dir == tmp_path  # not /app/frontend


def test_an_unknown_log_level_fails_with_a_clear_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HFRAID_LOG_LEVEL", "noisy")

    with pytest.raises(ValidationError) as failure:
        Settings()

    text = str(failure.value)
    assert "log_level" in text
    assert "noisy" in text.lower()  # the rejected value (uppercased by the validator)
    assert "INFO" in text  # the message names at least one allowed value
