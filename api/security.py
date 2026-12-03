"""Worker-only access and report signature checks (ADR 0002, threats T1-T4, T7)."""

import hmac
import logging
import time

from fastapi import Request

from api.config import ApiSettings
from api.errors import ApiProblem
from api.observability import client_ip
from gatekeeper.constants import FORWARD_TOKEN_HEADER, SIGNATURE_HEADER, TIMESTAMP_HEADER
from gatekeeper.signing import SignatureError, verify

logger = logging.getLogger("gatekeeper.api")


def get_settings(request: Request) -> ApiSettings:
    settings: ApiSettings = request.app.state.settings
    return settings


def _unauthorized(request: Request, reason: str) -> ApiProblem:
    logger.warning(
        "auth_failed", extra={"reason": reason, "path": request.url.path, "client_ip": client_ip(request)}
    )
    return ApiProblem(401, "unauthorized", "Missing or invalid credentials.")


def require_forward_token(request: Request) -> None:
    """Dependency for every /v1 route: only the Worker knows the forward token."""
    expected = get_settings(request).worker_forward_token.get_secret_value()
    supplied = request.headers.get(FORWARD_TOKEN_HEADER, "")
    if not hmac.compare_digest(supplied.encode(), expected.encode()):
        raise _unauthorized(request, "forward_token")


async def read_signed_body(request: Request) -> bytes:
    """Read at most MAX_REPORT_BYTES, then verify the HMAC over the raw bytes."""
    settings = get_settings(request)
    limit = settings.max_report_bytes
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise ApiProblem(413, "payload-too-large", f"The report exceeds {limit} bytes.")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > limit:
            raise ApiProblem(413, "payload-too-large", f"The report exceeds {limit} bytes.")
    try:
        verify(
            settings.report_hmac_secret.get_secret_value(),
            bytes(body),
            request.headers.get(TIMESTAMP_HEADER),
            request.headers.get(SIGNATURE_HEADER),
            now=int(time.time()),
            max_age_s=settings.signature_max_age_s,
        )
    except SignatureError as exc:
        raise _unauthorized(request, f"signature: {exc}") from exc
    return bytes(body)
