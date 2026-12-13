"""One JSON shape for every error the API returns.

AGENTS.md, "Conventions": errors are
``{"error": {"code", "message", "retryable"}}`` with content type
``application/json``. This module holds the two Pydantic models and the
handlers that turn HTTP errors, validation errors and unhandled exceptions
into that shape.
"""

from __future__ import annotations

import http
import logging
from typing import Any, Final

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)

#: From this status upwards the request may be worth repeating.
_RETRYABLE_FLOOR = 500


class ErrorBody(BaseModel):
    """The inner object of every error response."""

    code: str
    message: str
    retryable: bool


class ErrorEnvelope(BaseModel):
    """The complete body of every error response."""

    error: ErrorBody


#: What the OpenAPI document says about a failed validation: the envelope the
#: API really answers. ``create_app`` includes every router with this, so the
#: documented 422 is the body the client gets; FastAPI would describe its own
#: ``HTTPValidationError`` otherwise.
ERROR_RESPONSES: Final[dict[int | str, dict[str, Any]]] = {
    422: {
        "model": ErrorEnvelope,
        "description": "The request could not be validated.",
    },
}


def _code_for(status_code: int) -> str:
    """``404`` becomes ``not_found``; an unknown status keeps its number."""
    try:
        phrase = http.HTTPStatus(status_code).phrase
    except ValueError:
        return f"http_{status_code}"
    return phrase.lower().replace(" ", "_")


def _phrase_for(status_code: int) -> str:
    """The standard reason phrase, as the message when none is given."""
    try:
        return http.HTTPStatus(status_code).phrase
    except ValueError:  # pragma: no cover - no caller raises an unknown status
        return "Error"


def envelope_response(
    status_code: int, message: str | None = None, headers: dict[str, str] | None = None
) -> JSONResponse:
    """Build the one error shape as a JSON response."""
    envelope = ErrorEnvelope(
        error=ErrorBody(
            code=_code_for(status_code),
            message=message if message is not None else _phrase_for(status_code),
            retryable=status_code >= _RETRYABLE_FLOOR,
        )
    )
    return JSONResponse(envelope.model_dump(), status_code=status_code, headers=headers)


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    """HTTPException anywhere in the app, including a wrong method (405)."""
    detail = exc.detail if exc.detail is not None else None
    message = str(detail) if detail else None
    headers: dict[str, str] | None = dict(exc.headers) if exc.headers else None
    return envelope_response(exc.status_code, message, headers)


async def validation_exception_handler(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """A request that failed input validation (422)."""
    del request, exc  # the error details are for the developer, not the response
    return envelope_response(422, "The request could not be validated.")


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """An exception nobody caught (500). The message is generic; the traceback goes to the log."""
    logger.exception("Unhandled exception while handling %s %s", request.method, request.url.path)
    del exc
    return envelope_response(500, "Internal server error.")


def register_error_handlers(app: FastAPI) -> None:
    """Put the three handlers on *app*."""
    handlers: dict[Any, Any] = {
        StarletteHTTPException: http_exception_handler,
        RequestValidationError: validation_exception_handler,
        Exception: unhandled_exception_handler,
    }
    for exception_class, handler in handlers.items():
        app.add_exception_handler(exception_class, handler)
