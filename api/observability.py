"""JSON logging, request/trace id, security headers, Sentry (spec: api.md §12)."""

import json
import logging
import re
import sys
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import sentry_sdk
from fastapi import FastAPI, Request, Response

from api.config import ApiSettings
from api.errors import unhandled_error_response
from gatekeeper.constants import REQUEST_ID_HEADER, SENTRY_REQUEST_HEADERS

_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{1,100}$")
_STANDARD_LOG_FIELDS = frozenset(vars(logging.LogRecord("", 0, "", 0, "", None, None)).keys()) | {"message"}

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}
_DOCS_PATHS = frozenset({"/docs", "/redoc"})


class JsonFormatter(logging.Formatter):
    """One JSON object per line; extra fields passed via ``extra=`` are included."""

    def format(self, record: logging.LogRecord) -> str:
        entry: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        entry.update({k: v for k, v in vars(record).items() if k not in _STANDARD_LOG_FIELDS})
        if record.exc_info:
            entry["exc"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging(level: str) -> None:
    logger = logging.getLogger("gatekeeper")
    if not any(isinstance(h.formatter, JsonFormatter) for h in logger.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.setLevel(level)


def init_sentry(settings: ApiSettings) -> None:
    if settings.sentry_dsn is None:
        return
    sentry_sdk.init(
        dsn=settings.sentry_dsn.get_secret_value(),
        environment=settings.app_env.value,
        traces_sample_rate=settings.sentry_traces_sample_rate,
        # SDK 3 sends Python logs (INFO and above) as Sentry logs by default. It also collects user info,
        # bodies and frame locals by default: turn those off (signing.verify() holds the HMAC secret) and
        # send only allow-listed request headers, never the forward token or signature.
        data_collection={
            "user_info": False,
            "http_bodies": [],
            "cookies": {"mode": "off"},
            "url_query_params": {"mode": "off"},
            "http_headers": {"request": {"mode": "allowlist", "terms": list(SENTRY_REQUEST_HEADERS)}},
            "stack_frame_variables": False,
        },
    )


def install_request_middleware(app: FastAPI) -> None:
    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        incoming = request.headers.get(REQUEST_ID_HEADER, "")
        trace_id = incoming if _SAFE_REQUEST_ID.fullmatch(incoming) else uuid.uuid4().hex
        request.state.trace_id = trace_id
        sentry_sdk.set_tag("trace_id", trace_id)
        try:
            response = await call_next(request)
        except Exception as exc:  # noqa: BLE001  # pylint: disable=broad-exception-caught  # last line of defence
            response = unhandled_error_response(request, exc)
        response.headers[REQUEST_ID_HEADER] = trace_id
        for name, value in SECURITY_HEADERS.items():
            if name == "Content-Security-Policy" and request.url.path in _DOCS_PATHS:
                continue  # interactive docs (non-prod only) need scripts
            response.headers.setdefault(name, value)
        return response


def client_ip(request: Request) -> str:
    """Cloudflare puts the real client address in CF-Connecting-IP (forwarded by the Worker)."""
    return request.headers.get("CF-Connecting-IP") or (request.client.host if request.client else "unknown")
