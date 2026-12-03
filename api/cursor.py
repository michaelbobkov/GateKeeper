"""Opaque keyset cursor for the changes list: base64url(JSON {"t": created_at, "id": build id})."""

import base64
import binascii
import json
from dataclasses import dataclass
from datetime import datetime

MAX_CURSOR_LENGTH = 200


class CursorError(ValueError):
    """The cursor was not produced by this API."""


@dataclass(frozen=True)
class Cursor:
    created_at: datetime
    build_id: int


def encode_cursor(cursor: Cursor) -> str:
    payload = json.dumps({"t": cursor.created_at.isoformat(), "id": cursor.build_id}, separators=(",", ":"))
    return base64.urlsafe_b64encode(payload.encode()).decode().rstrip("=")


def decode_cursor(value: str) -> Cursor:
    if len(value) > MAX_CURSOR_LENGTH:
        raise CursorError("cursor too long")
    try:
        raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
        data = json.loads(raw)
    except (binascii.Error, ValueError) as exc:
        raise CursorError("cursor is not valid") from exc
    if not isinstance(data, dict) or not isinstance(data.get("t"), str):
        raise CursorError("cursor is not valid")
    build_id = data.get("id")
    if not isinstance(build_id, int) or isinstance(build_id, bool) or build_id < 1:
        raise CursorError("cursor is not valid")
    try:
        created_at = datetime.fromisoformat(data["t"])
    except ValueError as exc:
        raise CursorError("cursor is not valid") from exc
    if created_at.tzinfo is None:
        raise CursorError("cursor is not valid")
    return Cursor(created_at=created_at, build_id=build_id)
