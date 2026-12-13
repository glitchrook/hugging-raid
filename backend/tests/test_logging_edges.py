"""The logging setup against its decided corners (decisions 5 and 6).

Decision 5: a record whose format arguments are a mapping is redacted and
formatted, and produces no logging error.
Decision 6: after the application configures logging, the root logger has
exactly one handler, the application's own, even if something had called
logging.basicConfig() before; a token logged after that is emitted once,
redacted.

Like test_logging_setup.py, these check the real stderr (capfd), not caplog.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterator

import pytest

from hugging_raid.logging_setup import REDACTED, configure_logging

# Obviously fake, token-shaped, built in code: nothing real can appear here.
TOKEN = "hf_" + "A1b2C3d4E5f6G7h8I9j0K1L2m3"
ORG_TOKEN = "api_org_" + "q1W2e3R4t5Y6u7I8o9P0"


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Put the root logger back after a test broke it on purpose."""
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    try:
        yield
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)


class _Secret:
    """A non-string argument whose str() is a token."""

    def __str__(self) -> str:
        return TOKEN


# Decision 5: the arguments of a record can be a mapping; the values are
# redacted in place, the record still formats, and no logging error appears.
def test_mapping_arguments_are_redacted_and_formatted(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").info("token %(name)s", {"name": TOKEN})

    stderr = capfd.readouterr().err
    assert "--- Logging error ---" not in stderr
    assert TOKEN not in stderr
    assert f"token {REDACTED}" in stderr


# Decision 6: a handler installed by logging.basicConfig() before
# configure_logging() is removed and closed, so the root logger ends with the
# one redacting handler and a token is emitted exactly once, redacted.
def test_after_basic_config_configure_logging_leaves_one_handler(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    logging.basicConfig(force=True)
    configure_logging()

    root = logging.getLogger()
    ours = [
        handler
        for handler in root.handlers
        if getattr(handler, "hugging_raid_redacting_handler", False)
    ]
    assert len(root.handlers) == 1, f"handlers: {root.handlers}"
    assert len(ours) == 1
    assert root.handlers[0] is ours[0]

    logging.getLogger("hugging_raid.demo").error("token=%s", TOKEN)

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr, "the foreign handler leaked the token in clear"
    assert stderr.count(REDACTED) == 1, "the token must be emitted exactly once"


@pytest.mark.parametrize(
    "message",
    [
        lambda: f"{TOKEN} at the very start",
        lambda: f"at the very end {TOKEN}",
        lambda: f"{TOKEN}{ORG_TOKEN}",
    ],
)
def test_tokens_at_the_edges_of_a_message(
    restore_logging: None,
    capfd: pytest.CaptureFixture[str],
    message: Callable[[], str],
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").error(message())

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert ORG_TOKEN not in stderr


def test_several_tokens_in_one_line_are_all_redacted(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").error("first %s second %s third", TOKEN, ORG_TOKEN)

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr and ORG_TOKEN not in stderr
    assert stderr.count(REDACTED) == 2


def test_a_token_passed_as_a_non_string_argument(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").error("download failed: %s", _Secret())

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert f"download failed: {REDACTED}" in stderr


def test_a_token_in_an_authorization_header_value(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").info("Authorization: Bearer %s", TOKEN)

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert f"Bearer {REDACTED}" in stderr


def test_a_token_inside_an_exception_message_and_its_traceback(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    class TokenError(Exception):
        """Local, to keep the traceback in this test."""

    try:
        raise TokenError(f"auth failed for {TOKEN}")
    except TokenError:
        logging.getLogger("hugging_raid.demo").exception("request failed")

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert f"auth failed for {REDACTED}" in stderr
    assert "TokenError" in stderr  # the traceback itself is still there


def test_short_names_survive_a_real_log_line(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").info(
        "call hf_xet, hf_hub_download or huggingface_hub; the field is hf_oauth__refresh_token"
    )

    stderr = capfd.readouterr().err
    for name in ("hf_xet", "hf_hub_download", "huggingface_hub", "hf_oauth__refresh_token"):
        assert name in stderr
    assert REDACTED not in stderr


def test_two_calls_of_configure_logging_keep_one_handler(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    # pytest keeps its own handlers on the root logger, so what the second call
    # must not do is add another of ours (test_logging_setup.py covers the same
    # idempotency; this one also checks the rendered line).
    configure_logging()
    count_after_the_first_call = len(logging.getLogger().handlers)
    configure_logging()

    root = logging.getLogger()
    ours = [
        handler
        for handler in root.handlers
        if getattr(handler, "hugging_raid_redacting_handler", False)
    ]
    assert len(ours) == 1
    assert len(root.handlers) == count_after_the_first_call

    logging.getLogger("hugging_raid.demo").error("token=%s", TOKEN)
    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert stderr.count(REDACTED) == 1
