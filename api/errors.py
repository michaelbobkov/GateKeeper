"""RFC 9457 problem details and exception handlers (no internals leak, OWASP A10)."""

import logging
from http import HTTPStatus
from typing import Any

import sentry_sdk
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

PROBLEM_TYPE_PREFIX = "urn:gatekeeper:problem:"
PROBLEM_MEDIA_TYPE = "application/problem+json"

logger = logging.getLogger("gatekeeper.api")


class ApiProblem(Exception):  # noqa: N818  # named after RFC 9457 "problem details"
    """Raise to answer with a problem response."""

    def __init__(
        self,
        status: int,
        slug: str,
        detail: str | None = None,
        *,
        title: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail or slug)
        self.status = status
        self.slug = slug
        self.detail = detail
        self.title = title or HTTPStatus(status).phrase
        self.extra = extra


def problem_response(
    status: int,
    slug: str,
    title: str,
    detail: str | None = None,
    *,
    trace_id: str,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    body: dict[str, Any] = {"type": PROBLEM_TYPE_PREFIX + slug, "title": title, "status": status}
    if detail:
        body["detail"] = detail
    body["trace_id"] = trace_id
    if extra:
        body.update(extra)
    return JSONResponse(body, status_code=status, media_type=PROBLEM_MEDIA_TYPE, headers=headers)


def _trace_id(request: Request) -> str:
    return str(getattr(request.state, "trace_id", "unknown"))


def _slug(status: int) -> str:
    return HTTPStatus(status).phrase.lower().replace(" ", "-")


async def _api_problem(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiProblem)  # noqa: S101 - registered for ApiProblem only
    return problem_response(
        exc.status, exc.slug, exc.title, exc.detail, trace_id=_trace_id(request), extra=exc.extra
    )


async def _http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101 - registered for HTTPException only
    status = exc.status_code
    headers = dict(exc.headers) if exc.headers else None
    return problem_response(
        status, _slug(status), HTTPStatus(status).phrase, trace_id=_trace_id(request), headers=headers
    )


async def _validation_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101 - registered for validation errors only
    errors = [
        {"loc": list(err.get("loc", ())), "msg": err.get("msg", ""), "type": err.get("type", "")}
        for err in exc.errors()
    ]
    return problem_response(
        422,
        "validation-error",
        "Unprocessable Content",
        "The request does not match the API contract.",
        trace_id=_trace_id(request),
        extra={"errors": jsonable_encoder(errors)},
    )


def unhandled_error_response(request: Request, exc: Exception) -> JSONResponse:
    """Called by the request middleware: report to Sentry, log the stack, answer generically (fail closed)."""
    sentry_sdk.capture_exception(exc)
    logger.error("unhandled_error", exc_info=exc, extra={"path": request.url.path})
    return problem_response(500, "internal-error", "Internal Server Error", trace_id=_trace_id(request))


def register_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiProblem, _api_problem)
    app.add_exception_handler(StarletteHTTPException, _http_exception)
    app.add_exception_handler(RequestValidationError, _validation_error)
