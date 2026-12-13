"""The guards in conftest.py keep the two promises of AGENTS.md, rule 10."""

import importlib.util
import socket
from pathlib import Path
from typing import Protocol, cast

import httpx
import pytest

# RFC 5737 reserves 192.0.2.0/24 for documentation. Nothing answers there.
DOCUMENTATION_ADDRESS = ("192.0.2.1", 9)
DOCUMENTATION_URL = "http://192.0.2.1:9/"
LOOPBACK = "127.0.0.1"
GUARD_MESSAGE = "unit tests are offline"

CANARY = """
import pytest


@pytest.mark.integration
def test_touches_the_hub() -> None:
    raise AssertionError("it ran: integration tests need HFRAID_INTEGRATION=1")
"""

LOCAL_DAEMON_CANARY = """
import pytest


@pytest.mark.needs_local_daemon
def test_publishes_a_port() -> None:
    raise AssertionError("it ran: a published port needs the daemon on this machine")
"""

E2E_CANARY = """
import pytest


@pytest.mark.e2e
def test_deploys_the_image() -> None:
    raise AssertionError("it ran: e2e tests need HFRAID_E2E=1")
"""

CONFTEST = Path(__file__).with_name("conftest.py")
REPOSITORY = Path(__file__).resolve().parents[2]
EXPORT_SCRIPT = REPOSITORY / "scripts" / "export_openapi.py"


class _ExportModule(Protocol):
    """The part of scripts/export_openapi.py the test needs."""

    def schema_json(self) -> str: ...


def _load_export() -> _ExportModule:
    spec = importlib.util.spec_from_file_location("export_openapi", EXPORT_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return cast(_ExportModule, module)


def _listen(listener: socket.socket) -> tuple[str, int]:
    listener.bind((LOOPBACK, 0))
    listener.listen(1)
    host, port = listener.getsockname()[:2]
    return host, port


def test_a_unit_test_cannot_connect_off_the_machine() -> None:
    # Warnings are errors here, so a socket left open by the refusal would fail this test.
    with pytest.raises(OSError, match=GUARD_MESSAGE):
        socket.create_connection(DOCUMENTATION_ADDRESS, timeout=5)


def test_connect_ex_is_guarded_as_well() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock,
        pytest.raises(OSError, match=GUARD_MESSAGE),
    ):
        sock.connect_ex(DOCUMENTATION_ADDRESS)


def test_an_http_client_sees_an_ordinary_connection_failure() -> None:
    with pytest.raises(httpx.ConnectError, match=GUARD_MESSAGE):
        httpx.get(DOCUMENTATION_URL, timeout=5)


def test_a_unit_test_may_still_reach_loopback() -> None:
    with (
        socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener,
        socket.create_connection(_listen(listener), timeout=5) as connection,
    ):
        assert connection.getpeername() == listener.getsockname()


def test_an_integration_test_is_skipped_unless_the_owner_opts_in(pytester: pytest.Pytester) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_canary=CANARY)

    without_the_flag = pytester.runpytest_subprocess("-m", "integration", "-p", "no:cacheprovider")
    without_the_flag.assert_outcomes(skipped=1)


def test_the_opt_in_switch_lets_an_integration_test_run(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_canary=CANARY)
    monkeypatch.setenv("HFRAID_INTEGRATION", "1")

    with_the_flag = pytester.runpytest_subprocess("-m", "integration", "-p", "no:cacheprovider")
    # The canary fails on purpose: its failure is the proof that it ran.
    with_the_flag.assert_outcomes(failed=1)


def test_an_e2e_test_is_skipped_unless_the_owner_opts_in(pytester: pytest.Pytester) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_canary=E2E_CANARY)

    without_the_flag = pytester.runpytest_subprocess("-m", "e2e", "-p", "no:cacheprovider")
    without_the_flag.assert_outcomes(skipped=1)


def test_the_opt_in_switch_lets_an_e2e_test_run(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_canary=E2E_CANARY)
    monkeypatch.setenv("HFRAID_E2E", "1")

    with_the_flag = pytester.runpytest_subprocess("-m", "e2e", "-p", "no:cacheprovider")
    # The canary fails on purpose: its failure is the proof that it ran.
    with_the_flag.assert_outcomes(failed=1)


def test_a_local_daemon_test_runs_unless_told_the_daemon_is_elsewhere(
    pytester: pytest.Pytester,
) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_canary=LOCAL_DAEMON_CANARY)

    ran = pytester.runpytest_subprocess("-p", "no:cacheprovider")
    # The canary fails on purpose: its failure is the proof that it ran.
    ran.assert_outcomes(failed=1)


def test_a_local_daemon_test_is_skipped_where_the_daemon_is_the_hosts(
    pytester: pytest.Pytester, monkeypatch: pytest.MonkeyPatch
) -> None:
    pytester.makeconftest(CONFTEST.read_text(encoding="utf-8"))
    pytester.makepyfile(test_canary=LOCAL_DAEMON_CANARY)
    monkeypatch.setenv("HFRAID_LOCAL_DAEMON", "0")

    skipped = pytester.runpytest_subprocess("-rs", "-p", "no:cacheprovider")
    skipped.assert_outcomes(skipped=1)
    # The reason names the need, so a CI log says what was not proven.
    need = "needs the Docker daemon on the machine running the tests"
    skipped.stdout.fnmatch_lines(f"*SKIPPED*{need}*")


def test_the_openapi_export_is_offline_and_deterministic() -> None:
    export = _load_export()

    # Any network attempt would fail here: this test runs inside the socket
    # guard every unit test runs in. Two builds must produce the same schema,
    # byte for byte, because the generated client is committed.
    assert export.schema_json() == export.schema_json()
