"""HMAC-SHA256 report signatures (ADR 0002).

signature = HMAC-SHA256(secret, f"{timestamp}.".encode() + body), sent as ``sha256=<hex>``.
"""

import hashlib
import hmac
import re

from gatekeeper.constants import SIGNATURE_HEADER, SIGNATURE_PREFIX, TIMESTAMP_HEADER

_HEX_SIGNATURE = re.compile(r"^sha256=[0-9a-f]{64}$")
_TIMESTAMP = re.compile(r"^[0-9]{1,12}$")


class SignatureError(Exception):
    """The request signature is missing, malformed, wrong or expired."""


def _digest(secret: str, timestamp: str, body: bytes) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def sign(secret: str, body: bytes, *, now: int) -> dict[str, str]:
    """Return the two signature headers for ``body`` at unix time ``now``."""
    timestamp = str(now)
    return {
        TIMESTAMP_HEADER: timestamp,
        SIGNATURE_HEADER: SIGNATURE_PREFIX + _digest(secret, timestamp, body),
    }


def verify(
    secret: str,
    body: bytes,
    timestamp_header: str | None,
    signature_header: str | None,
    *,
    now: int,
    max_age_s: int,
) -> None:
    """Raise SignatureError unless the headers carry a fresh, valid signature of ``body``."""
    if not timestamp_header or not signature_header:
        raise SignatureError("missing signature headers")
    if not _TIMESTAMP.fullmatch(timestamp_header):
        raise SignatureError("invalid timestamp")
    if not _HEX_SIGNATURE.fullmatch(signature_header):
        raise SignatureError("invalid signature format")
    if abs(now - int(timestamp_header)) > max_age_s:
        raise SignatureError("signature expired")
    expected = SIGNATURE_PREFIX + _digest(secret, timestamp_header, body)
    if not hmac.compare_digest(expected, signature_header):
        raise SignatureError("signature mismatch")
