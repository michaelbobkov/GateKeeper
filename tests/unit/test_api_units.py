"""UNIT-A1 (problem details), UNIT-A2 (cursor)."""

import base64
import json
from datetime import UTC, datetime

import pytest

from api.cursor import Cursor, CursorError, decode_cursor, encode_cursor
from api.errors import problem_response


# UNIT-A1
def test_problem_response_shape() -> None:
    response = problem_response(409, "conflict", "Conflict", "already there", trace_id="abc")
    assert response.status_code == 409
    assert response.media_type == "application/problem+json"
    assert json.loads(bytes(response.body)) == {
        "type": "urn:gatekeeper:problem:conflict",
        "title": "Conflict",
        "status": 409,
        "detail": "already there",
        "trace_id": "abc",
    }


# UNIT-A2
def test_cursor_round_trip() -> None:
    cursor = Cursor(created_at=datetime(2026, 12, 3, 10, 0, tzinfo=UTC), build_id=42)
    assert decode_cursor(encode_cursor(cursor)) == cursor


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b'{"t": "2026-12-03T10:00:00+00:00"}',
        b'{"t": "yesterday", "id": 1}',
        b'{"t": "2026-12-03T10:00:00", "id": 1}',
        b'{"t": "2026-12-03T10:00:00+00:00", "id": "1"}',
        b'{"t": "2026-12-03T10:00:00+00:00", "id": -1}',
        b"[1, 2]",
    ],
)
def test_bad_cursor_is_rejected(payload: bytes) -> None:
    with pytest.raises(CursorError):
        decode_cursor(base64.urlsafe_b64encode(payload).decode().rstrip("="))


def test_non_base64_cursor_is_rejected() -> None:
    with pytest.raises(CursorError):
        decode_cursor("%%%")
