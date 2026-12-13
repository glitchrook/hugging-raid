"""Unit tests for the entrypoint's logic. Offline and fast: no Docker, no root.

The side-effecting half (chown as root, setuid, exec) is covered by the image tests
under tests/image/. The writability probe and its friends run as the plain host
user here, against temporary directories.
"""

from __future__ import annotations

import os
import signal
import stat
import sys
from pathlib import Path

import pytest

from hugging_raid import entrypoint
from hugging_raid.entrypoint import (
    DEFAULT_PUID,
    DEFAULT_UMASK,
    MAX_ID,
    EntrypointError,
    build_command,
    child_env,
    config_error,
    models_reason,
    parse_id,
    parse_umask,
    prepare_config,
    prepare_home,
    prepare_models,
    probe_writable,
    restore_signal_defaults,
)


class TestParseId:
    def test_missing_and_empty_give_the_default(self) -> None:
        assert parse_id("PUID", None, DEFAULT_PUID) == DEFAULT_PUID
        assert parse_id("PUID", "", DEFAULT_PUID) == DEFAULT_PUID
        assert parse_id("PUID", "   ", DEFAULT_PUID) == DEFAULT_PUID

    def test_plain_number(self) -> None:
        assert parse_id("PUID", "1000", DEFAULT_PUID) == 1000
        assert parse_id("PGID", "65534", DEFAULT_PUID) == 65534

    def test_surrounding_whitespace_is_tolerated(self) -> None:
        assert parse_id("PUID", " 1000\t", DEFAULT_PUID) == 1000

    def test_the_largest_fitting_id(self) -> None:
        assert parse_id("PUID", str(MAX_ID), DEFAULT_PUID) == MAX_ID

    @pytest.mark.parametrize(
        "raw",
        [
            "abc",
            "1000.5",
            "0x1f",
            "1000,",
            "1 000",
            "uid1000",
            "1_000",
            "+5",
            "\u0661\u0660\u0660\u0660",  # Arabic-Indic digits for 1000 (escaped)
            "\uff11\uff10\uff10\uff10",  # full-width digits (escaped)
        ],
    )
    def test_not_ascii_decimal_digits(self, raw: str) -> None:
        with pytest.raises(EntrypointError, match=r"PUID.*ASCII decimal digits"):
            parse_id("PUID", raw, DEFAULT_PUID)

    @pytest.mark.parametrize("raw", ["-1", "-1000"])
    def test_negative(self, raw: str) -> None:
        with pytest.raises(EntrypointError, match=r"PUID.*not be negative"):
            parse_id("PUID", raw, DEFAULT_PUID)

    @pytest.mark.parametrize("raw", [str(MAX_ID + 1), "99999999999999999999"])
    def test_does_not_fit(self, raw: str) -> None:
        with pytest.raises(EntrypointError, match=r"PUID.*does not fit"):
            parse_id("PUID", raw, DEFAULT_PUID)

    @pytest.mark.parametrize("name", ["PUID", "PGID"])
    def test_zero_is_root_and_refused(self, name: str) -> None:
        with pytest.raises(EntrypointError, match=name + "=0 means root"):
            parse_id(name, "0", DEFAULT_PUID)


class TestParseUmask:
    def test_missing_and_empty_give_the_default(self) -> None:
        assert parse_umask(None) == DEFAULT_UMASK == 0o022
        assert parse_umask("") == 0o022
        assert parse_umask("  ") == 0o022

    @pytest.mark.parametrize(
        ("raw", "value"),
        [
            ("022", 0o022),
            ("002", 0o002),
            ("2", 0o002),
            ("777", 0o777),
            ("0777", 0o777),
            (" 022 ", 0o022),
            ("000", 0),
        ],
    )
    def test_octal_values(self, raw: str, value: int) -> None:
        assert parse_umask(raw) == value

    @pytest.mark.parametrize("raw", ["8", "9", "abc", "0x22", "02.2", "-", "07_7"])
    def test_not_octal(self, raw: str) -> None:
        with pytest.raises(EntrypointError, match=r"UMASK.*octal digits"):
            parse_umask(raw)

    def test_above_0777(self) -> None:
        with pytest.raises(EntrypointError, match=r"UMASK.*above 0777"):
            parse_umask("1777")

    def test_negative_is_not_octal_digits(self) -> None:
        with pytest.raises(EntrypointError, match=r"UMASK.*octal digits"):
            parse_umask("-1")


class TestRestoreSignalDefaults:
    def test_ignored_signals_become_default_again(self) -> None:
        """The trap this guards against: an ignored disposition survives an exec."""
        touched = []
        for name in entrypoint.RESTORED_SIGNALS:
            number = getattr(signal, name, None)
            if not isinstance(number, signal.Signals):
                continue  # SIGXFZ and SIGXFSZ do not exist on every platform
            before = signal.getsignal(number)
            try:
                signal.signal(number, signal.SIG_IGN)
                touched.append((number, before))
            except (OSError, ValueError):
                pass  # a signal this process may not re-register
        try:
            restored = restore_signal_defaults()
            for number, _ in touched:
                assert signal.getsignal(number) is signal.SIG_DFL
                assert number in restored
        finally:
            for number, before in touched:
                signal.signal(number, before)

    def test_the_list_is_the_one_the_module_promises(self) -> None:
        assert entrypoint.RESTORED_SIGNALS == ("SIGPIPE", "SIGXFZ", "SIGXFSZ")

    def test_sigpipe_is_in_the_list_and_exists_here(self) -> None:
        assert hasattr(signal, "SIGPIPE")


class TestBuildCommand:
    def test_arguments_replace_the_default(self) -> None:
        assert build_command(["sh", "-c", "echo hi"]) == ["sh", "-c", "echo hi"]

    def test_without_arguments_the_default_command_starts(self) -> None:
        command = build_command([])
        assert command[0] == sys.executable
        assert command[1:] == list(entrypoint.DEFAULT_COMMAND)
        assert "hugging_raid.main:app" in command
        assert "--port" in command and "8080" in command

    def test_the_default_command_is_one_foreground_worker_on_8080(self) -> None:
        command = build_command([])
        tail = command[1:]
        assert tail.index("--workers") == tail.index("1") - 1
        assert tail.index("--port") == tail.index("8080") - 1


class TestChildEnv:
    def test_home_is_replaced_and_the_rest_kept(self) -> None:
        env = {"PATH": "/usr/bin", "HOME": "/root", "PUID": "1000"}
        child = child_env(env, Path("/config/home"))
        assert child["HOME"] == "/config/home"
        assert child["PATH"] == "/usr/bin"
        assert child["PUID"] == "1000"

    def test_the_input_is_not_mutated(self) -> None:
        env = {"HOME": "/root"}
        child_env(env, Path("/tmp"))
        assert env == {"HOME": "/root"}

    def test_home_is_added_when_missing(self) -> None:
        assert child_env({}, Path("/config/home")) == {"HOME": "/config/home"}


class TestProbeWritable:
    """The /config test: writability judged by doing, as the current user."""

    def test_a_writable_directory_probes_clean(self, tmp_path: Path) -> None:
        assert probe_writable(tmp_path) is None

    def test_a_successful_probe_leaves_nothing_behind(self, tmp_path: Path) -> None:
        before = {entry.name for entry in tmp_path.iterdir()}
        assert probe_writable(tmp_path) is None
        assert {entry.name for entry in tmp_path.iterdir()} == before

    @pytest.mark.needs_non_root
    def test_a_directory_without_write_permission_is_reported(self, tmp_path: Path) -> None:
        """Mode 0500 refuses the plain host user this test runs as."""
        target = tmp_path / "config"
        target.mkdir()
        target.chmod(0o500)
        try:
            failure = probe_writable(target)
        finally:
            target.chmod(0o700)  # restore, so pytest can clean tmp_path up
        assert failure is not None
        assert "Permission denied" in str(failure)

    def test_a_missing_directory_is_reported(self, tmp_path: Path) -> None:
        assert probe_writable(tmp_path / "absent") is not None


class TestModelsReason:
    """The /models test: permission bits and the read-only flag, nothing created."""

    def test_a_usable_directory_has_no_reason(self, tmp_path: Path) -> None:
        assert models_reason(tmp_path) is None

    def test_judging_creates_nothing(self, tmp_path: Path) -> None:
        models_reason(tmp_path)
        assert list(tmp_path.iterdir()) == []

    @pytest.mark.needs_non_root
    def test_a_directory_the_user_cannot_write_has_a_reason(self, tmp_path: Path) -> None:
        """Mode 0500 leaves the owner without write permission; the bits refuse."""
        target = tmp_path / "models"
        target.mkdir()
        target.chmod(0o500)
        try:
            reason = models_reason(target)
        finally:
            target.chmod(0o700)  # restore, so pytest can clean tmp_path up
        assert reason is not None
        assert f"uid {os.geteuid()}" in reason

    def test_a_missing_directory_has_a_reason(self, tmp_path: Path) -> None:
        assert models_reason(tmp_path / "absent") is not None


class TestConfigError:
    def test_names_the_directory_the_ids_and_the_reason(self) -> None:
        message = config_error(Path("/config"), OSError(13, "Permission denied"), [])
        assert "/config" in message
        assert f"uid {os.geteuid()} gid {os.getegid()}" in message
        assert "Permission denied" in message
        assert "note" not in message

    def test_carries_the_notes_from_the_root_preparation(self) -> None:
        message = config_error(
            Path("/config"), OSError(30, "Read-only file system"), ["note one", "note two"]
        )
        assert "note one" in message
        assert "note two" in message


class TestPrepareHome:
    def test_creates_home_on_config_with_mode_0700(self, tmp_path: Path) -> None:
        home = prepare_home(tmp_path)
        assert home == tmp_path / entrypoint.HOME_DIRNAME
        assert home.is_dir()
        assert stat.S_IMODE(home.stat().st_mode) == 0o700

    def test_falls_back_to_tmp_with_one_warning_when_the_user_cannot_use_it(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
    ) -> None:
        home = tmp_path / entrypoint.HOME_DIRNAME
        home.mkdir()
        real_access = os.access

        def refuse_home(path: str | os.PathLike[str], mode: int) -> bool:
            if Path(path) == home:
                return False
            return real_access(path, mode)

        monkeypatch.setattr(os, "access", refuse_home)
        assert prepare_home(tmp_path) == Path("/tmp")
        error = capsys.readouterr().err
        assert "warning" in error
        assert str(home) in error
        assert "/tmp" in error


class TestBestEffortPreparation:
    """Chown and chmod as root are notes, not stops. The host user stands in for a
    refusing filesystem: it may chown and chmod its own files, never another
    user's. What a root start really does is the image tests' business."""

    def test_prepare_config_adds_the_owner_write_bits(self, tmp_path: Path) -> None:
        target = tmp_path / "config"
        target.mkdir()
        target.chmod(0o500)
        assert prepare_config(target, os.getuid(), os.getgid()) is None
        assert stat.S_IMODE(target.stat().st_mode) == 0o700

    @pytest.mark.needs_non_root
    def test_prepare_config_keeps_a_refused_chown_as_a_note(self, tmp_path: Path) -> None:
        note = prepare_config(tmp_path, 12345, 12345)
        assert note is not None
        assert str(tmp_path) in note
        assert "failed" in note

    def test_prepare_models_adds_the_owner_write_bits(self, tmp_path: Path) -> None:
        assert prepare_models(tmp_path, os.getuid(), os.getgid()) is None
        assert stat.S_IMODE(tmp_path.stat().st_mode) & 0o700 == 0o700

    @pytest.mark.needs_non_root
    def test_prepare_models_keeps_a_refused_chown_as_a_note(self, tmp_path: Path) -> None:
        note = prepare_models(tmp_path, 12345, 12345)
        assert note is not None
        assert str(tmp_path) in note


class TestDefaults:
    def test_the_documented_defaults(self) -> None:
        assert (DEFAULT_PUID, entrypoint.DEFAULT_PGID, DEFAULT_UMASK) == (1000, 1000, 0o022)

    def test_max_id_is_the_signed_32_bit_limit(self) -> None:
        assert MAX_ID == 2**31 - 1

    def test_validation_error_is_the_module_own_type(self) -> None:
        assert issubclass(EntrypointError, Exception)


def test_module_does_not_import_the_application() -> None:
    """The entrypoint must run before and without the application it starts."""
    source = Path(entrypoint.__file__).read_text(encoding="utf-8")
    assert "hugging_raid.main:app" in source  # the uvicorn target, a plain string
    assert "import hugging_raid" not in source
    assert "from hugging_raid" not in source


def test_child_env_matches_os_environ_shape(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("A_VARIABLE", "a value")
    child = child_env(os.environ, Path("/config/home"))
    assert child == {**os.environ, "HOME": "/config/home"}
