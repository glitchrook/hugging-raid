"""The one logging setup: stderr, one handler, idempotent, redacting.

Redaction is checked against the real stderr (``capfd``), not against
``caplog``: the filter and the formatter run inside our own handler, and
``caplog`` records are captured before that.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator

import pytest

from hugging_raid.logging_setup import (
    REDACTED,
    UVICORN_LOGGER_NAMES,
    TokenRedactionFilter,
    configure_logging,
    redact_tokens,
)

# Obviously fake, token-shaped, built in code: nothing real can appear here.
TOKEN = "hf_" + "A1b2C3d4E5f6G7h8I9j0K1L2m3"
ORG_TOKEN = "api_org_" + "q1W2e3R4t5Y6u7I8o9P0"


@pytest.fixture
def restore_logging() -> Iterator[None]:
    """Put the root logger and the uvicorn loggers back after a test."""
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    uvicorn_loggers = [logging.getLogger(name) for name in UVICORN_LOGGER_NAMES]
    saved_uvicorn = [(lg.handlers[:], lg.propagate, lg.level) for lg in uvicorn_loggers]
    try:
        yield
    finally:
        root.handlers[:] = saved_handlers
        root.setLevel(saved_level)
        for uvicorn_logger, (handlers, propagate, level) in zip(
            uvicorn_loggers, saved_uvicorn, strict=True
        ):
            uvicorn_logger.handlers[:] = handlers
            uvicorn_logger.propagate = propagate
            uvicorn_logger.setLevel(level)


@pytest.mark.parametrize(
    "shape",
    [
        TOKEN,
        ORG_TOKEN,
        f"Bearer {TOKEN}",
        f"https://huggingface.co/api/models?token={TOKEN}",
        f"first {TOKEN} second {ORG_TOKEN} last",
    ],
)
def test_token_shapes_are_redacted(shape: str) -> None:
    assert redact_tokens(shape) == shape.replace(TOKEN, REDACTED).replace(ORG_TOKEN, REDACTED)


@pytest.mark.parametrize(
    "name",
    [
        "hf_xet",
        "hf_hub_download",
        "huggingface_hub",
        "hf_oauth__refresh_token",
        "api_org",
        "hf_",
    ],
)
def test_short_names_survive(name: str) -> None:
    sentence = f"call {name} to download"
    assert redact_tokens(sentence) == sentence


def _ours(logger: logging.Logger) -> list[logging.Handler]:
    """Our redacting handlers among *logger*'s handlers."""
    return [
        handler
        for handler in logger.handlers
        if getattr(handler, "hugging_raid_redacting_handler", False)
    ]


def test_configure_logging_is_idempotent(restore_logging: None) -> None:
    root = logging.getLogger()

    configure_logging()
    handler_count_after_the_first_call = len(root.handlers)
    configure_logging()

    assert len(_ours(root)) == 1
    assert len(root.handlers) == handler_count_after_the_first_call


def test_the_uvicorn_loggers_use_the_same_handler(restore_logging: None) -> None:
    configure_logging()
    ours = _ours(logging.getLogger())[0]

    for name in UVICORN_LOGGER_NAMES:
        uvicorn_logger = logging.getLogger(name)
        assert uvicorn_logger.handlers == []
        assert uvicorn_logger.propagate is True
        assert ours in logging.getLogger().handlers


def test_a_message_and_its_arguments_are_redacted(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    logging.getLogger("hugging_raid.demo").error("token=%s", TOKEN)
    logging.getLogger("hugging_raid.demo").error(f"inline {TOKEN}\nsecond line {ORG_TOKEN}")

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert ORG_TOKEN not in stderr
    assert stderr.count(REDACTED) >= 3  # one in the argument, two in the lines


def test_a_traceback_is_redacted(restore_logging: None, capfd: pytest.CaptureFixture[str]) -> None:
    configure_logging()

    try:
        raise ValueError(TOKEN)
    except ValueError:
        logging.getLogger("hugging_raid.demo").exception("download failed")

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert "ValueError: [REDACTED]" in stderr
    assert "download failed" in stderr


def test_an_access_log_line_built_from_arguments_is_redacted(
    restore_logging: None, capfd: pytest.CaptureFixture[str]
) -> None:
    configure_logging()

    # uvicorn.access logs '%s - "%s %s HTTP/%s" %d' with the request line in the
    # arguments; the filter must reach into them. The status is 500 because a
    # quiet access log keeps failures, while a successful GET would be dropped.
    logging.getLogger("uvicorn.access").info(
        '%s - "%s %s HTTP/%s" %d',
        "10.0.0.1",
        "GET",
        f"/models?token={TOKEN}",
        "1.1",
        500,
    )

    stderr = capfd.readouterr().err
    assert TOKEN not in stderr
    assert "10.0.0.1" in stderr


def test_the_filter_keeps_the_record_alive() -> None:
    record = logging.LogRecord(
        name="demo",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg=TOKEN,
        args=(),
        exc_info=None,
    )

    assert TokenRedactionFilter().filter(record) is True
    assert record.getMessage() == REDACTED


def test_mapping_arguments_stay_a_mapping_with_redacted_values() -> None:
    # ``logger.info("token %(name)s", {"name": token})``: LogRecord stores the
    # arguments as the mapping itself, and %-formatting needs the keys, so the
    # values are redacted in place instead of the mapping being flattened into
    # a tuple of its keys.
    record = logging.LogRecord(
        name="demo",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="token %(name)s",
        args=({"name": TOKEN},),  # LogRecord unwraps this into the bare mapping
        exc_info=None,
    )

    assert TokenRedactionFilter().filter(record) is True
    assert isinstance(record.args, dict)
    assert record.args == {"name": REDACTED}
    assert record.getMessage() == f"token {REDACTED}"


def test_tuple_arguments_keep_their_shape() -> None:
    record = logging.LogRecord(
        name="demo",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="first %s then %d",
        args=(TOKEN, 7),
        exc_info=None,
    )

    assert TokenRedactionFilter().filter(record) is True
    assert isinstance(record.args, tuple)
    assert record.args == (REDACTED, 7)
    assert record.getMessage() == f"first {REDACTED} then 7"


def test_a_foreign_handler_is_removed_and_closed(restore_logging: None) -> None:
    # logging.basicConfig() leaves a handler of someone else's on the root
    # logger; configure_logging removes and closes it, so exactly one handler
    # remains and nothing writes around the redaction.
    closed: list[bool] = []

    class _Foreign(logging.Handler):
        def close(self) -> None:
            closed.append(True)
            super().close()

    root = logging.getLogger()
    foreign = _Foreign()
    root.addHandler(foreign)
    try:
        configure_logging()
    finally:
        root.removeHandler(foreign)  # a no-op when configure_logging took it

    assert foreign not in root.handlers
    assert closed == [True]
    assert root.handlers == _ours(root)
