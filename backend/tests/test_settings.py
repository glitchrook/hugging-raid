"""Settings come from HFRAID_ environment variables, with sane defaults."""

from pathlib import Path

import pytest

from hugging_raid.settings import Settings


def test_the_defaults_match_the_container_layout() -> None:
    settings = Settings()

    assert str(settings.static_dir) == "/app/frontend"
    assert settings.log_level == "INFO"
    assert settings.update_check_hours == 0  # the periodic check is off (D28)
    assert settings.download_workers == 4  # four files in flight (D5, amended 2026-12-09)


def test_static_dir_comes_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("HFRAID_STATIC_DIR", str(tmp_path / "dist"))

    assert Settings().static_dir == tmp_path / "dist"


def test_the_log_level_accepts_any_case(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HFRAID_LOG_LEVEL", "debug")

    assert Settings().log_level == "DEBUG"


def test_the_update_check_hours_come_from_the_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HFRAID_UPDATE_CHECK_HOURS", "6")

    assert Settings().update_check_hours == 6.0


def test_the_download_workers_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HFRAID_DOWNLOAD_WORKERS", "8")

    assert Settings().download_workers == 8


def test_zero_download_workers_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HFRAID_DOWNLOAD_WORKERS", "0")

    with pytest.raises(ValueError, match="download_workers"):
        Settings()


def test_an_unknown_log_level_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HFRAID_LOG_LEVEL", "LOUD")

    with pytest.raises(ValueError, match="log_level"):
        Settings()


def test_a_negative_update_check_interval_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HFRAID_UPDATE_CHECK_HOURS", "-1")

    with pytest.raises(ValueError, match="update_check_hours"):
        Settings()
