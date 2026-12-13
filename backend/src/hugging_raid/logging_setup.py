"""The one place that configures logging.

One handler, on stderr, with token redaction, so that uvicorn's lines and our
own go through the same setup (AGENTS.md, hard rule 5: the Hub token is
secret). After ``configure_logging`` the root logger holds exactly one
handler, the redacting one: every handler that was there before — one left by
``logging.basicConfig()``, one of ours from an earlier call — is removed and
closed, so nothing writes around the redaction.

The access log stays on but is quiet by default: a successful GET of a static
file and a successful API poll are noise once the application logs the events
behind them. ``HFRAID_ACCESS_LOG=full`` puts every access line back.
"""

from __future__ import annotations

import logging
import re
import sys
from collections.abc import Mapping

#: What a redacted token looks like in every log line.
REDACTED = "[REDACTED]"

# huggingface_hub 2.4.0 defines no token pattern of its own; it only knows the
# prefixes, checking ``token.startswith("api_org")`` (``_login.py``, line 426)
# and ``startswith("hf_")`` elsewhere. We redact these shapes:
#   hf_ + 20 or more letters/digits  -> personal access and fine-grained tokens
#   api_org_ + 16 or more            -> organisation tokens
# A lookbehind keeps longer identifiers intact, and underscores never match, so
# hf_xet, hf_hub_download, huggingface_hub and hf_oauth__refresh_token survive.
_TOKEN_PATTERN = re.compile(r"(?<![A-Za-z0-9])(?:hf_[A-Za-z0-9]{20,}|api_org_[A-Za-z0-9]{16,})")

_OWN_HANDLER_ATTRIBUTE = "hugging_raid_redacting_handler"
UVICORN_LOGGER_NAMES = ("uvicorn", "uvicorn.error", "uvicorn.access")
_HUB_LIBRARY_LOGGER_NAMES = ("httpx2", "huggingface_hub")
_ACCESS_LOG_MODES = ("quiet", "full")
_POLLING_METHODS = frozenset({"GET", "HEAD"})
_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def redact_tokens(text: str) -> str:
    """Return *text* with everything shaped like a Hub token replaced."""
    return _TOKEN_PATTERN.sub(REDACTED, text)


class TokenRedactionFilter(logging.Filter):
    """Redact tokens in the message and in each ``%``-format argument.

    uvicorn's access logger passes the request line as arguments, so the
    arguments need the same treatment as the message. Arguments that are a
    mapping stay a mapping (``%``-formatting needs the keys) and a tuple
    keeps its shape.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = redact_tokens(record.msg)
        if record.args:
            if isinstance(record.args, Mapping):
                record.args = {
                    key: redact_tokens(value) if isinstance(value, str) else value
                    for key, value in record.args.items()
                }
            else:
                record.args = tuple(
                    redact_tokens(argument) if isinstance(argument, str) else argument
                    for argument in record.args
                )
        return True


class RedactingFormatter(logging.Formatter):
    """Format the record, then redact the whole rendered line.

    Running the redaction over the finished text also covers multi-line
    messages and tracebacks, which ``Formatter`` renders from ``exc_info``
    after any filter has run.
    """

    def format(self, record: logging.LogRecord) -> str:
        return redact_tokens(super().format(record))


class AccessLogFilter(logging.Filter):
    """Drop the two successful access lines the console does not need.

    uvicorn's access logger passes the request's facts as ``%``-format
    arguments: ``(client, method, path, http_version, status)``. The path is
    the third argument and the status the last one. Records in another shape
    are kept: a filter must never turn an unknown line into silence.
    """

    def __init__(self, mode: str = "quiet") -> None:
        super().__init__()
        self.mode = _validate_access_log_mode(mode)

    def filter(self, record: logging.LogRecord) -> bool:
        if self.mode == "full":
            return True
        if not isinstance(record.args, tuple) or len(record.args) < 5:
            return True
        method, path, status = record.args[1], record.args[2], record.args[-1]
        if not isinstance(method, str) or not isinstance(path, str):
            return True
        if not isinstance(status, int) or isinstance(status, bool):
            return True
        if status != 200:
            return True
        if path == "/api" or path.startswith("/api/"):
            return method not in _POLLING_METHODS
        return False


def _validate_access_log_mode(mode: str) -> str:
    """Normalise and check the one access-log setting."""
    normalized = mode.lower()
    if normalized not in _ACCESS_LOG_MODES:
        raise ValueError(f"the access log mode must be one of {_ACCESS_LOG_MODES}")
    return normalized


def configure_logging(level: str = "INFO", access_log: str = "quiet") -> None:
    """Point the root logger and uvicorn's loggers at one redacting handler."""
    mode = _validate_access_log_mode(access_log)
    root = logging.getLogger()

    # Whoever wrote before us — logging.basicConfig(), an earlier call of
    # ours — leaves handlers that would emit around the redaction. Remove
    # and close them all, so exactly one handler remains, ours.
    for existing in list(root.handlers):
        root.removeHandler(existing)
        existing.close()

    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(RedactingFormatter(_FORMAT))
    handler.addFilter(TokenRedactionFilter())
    setattr(handler, _OWN_HANDLER_ATTRIBUTE, True)
    root.addHandler(handler)
    root.setLevel(level)

    # uvicorn attaches its own handlers (stdout among them) in ``Config`` before
    # it imports this package. Sending its loggers to the root logger makes
    # their lines flow through the one handler above, redaction included.
    for name in UVICORN_LOGGER_NAMES:
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers.clear()
        uvicorn_logger.propagate = True

    access_logger = logging.getLogger("uvicorn.access")
    access_logger.filters = [AccessLogFilter(mode)]

    # The application logs its own Hub calls with the repository and the
    # outcome, so the library's request-level INFO lines are duplication.
    # Its warnings and errors still reach the root handler.
    for name in _HUB_LIBRARY_LOGGER_NAMES:
        logging.getLogger(name).setLevel(logging.WARNING)
