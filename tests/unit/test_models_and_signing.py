"""UNIT-U6 (report model), UNIT-U7 and UNIT-U8 (signing, ADR 0002)."""

import hashlib
import hmac

import pytest
from pydantic import ValidationError

from gatekeeper.models import Report
from gatekeeper.signing import SignatureError, sign, verify
from tests.conftest import CHANGE_A, SHA_1, report_dict

SECRET = "s" * 32
NOW = 1_800_000_000


# UNIT-U6
def test_valid_report_is_accepted() -> None:
    report = Report.model_validate(report_dict())
    assert report.build.change_id == CHANGE_A
    assert len(report.tests) == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("change_id", "I123"),
        ("change_id", "a" * 41),
        ("commit_sha", "XYZ"),
        ("patchset", 0),
        ("pylint_score", 10.5),
        ("coverage", -1),
        ("status", "unstable"),
        ("external_id", "bad id with spaces"),
    ],
)
def test_invalid_build_fields_are_rejected(field: str, value: object) -> None:
    data = report_dict()
    data["build"][field] = value
    with pytest.raises(ValidationError):
        Report.model_validate(data)


def test_unknown_fields_are_rejected() -> None:
    data = report_dict()
    data["build"]["is_admin"] = True
    with pytest.raises(ValidationError):
        Report.model_validate(data)


def test_test_name_length_and_count_limits() -> None:
    with pytest.raises(ValidationError):
        Report.model_validate(report_dict(tests=[{"name": "x" * 1001, "outcome": "passed", "duration_s": 0}]))
    too_many = [{"name": f"t{i}", "outcome": "passed", "duration_s": 0} for i in range(20_001)]
    with pytest.raises(ValidationError):
        Report.model_validate(report_dict(tests=too_many))


def test_report_round_trips_through_json() -> None:
    report = Report.model_validate(report_dict(commit_sha=SHA_1))
    assert Report.model_validate_json(report.model_dump_json()) == report


# UNIT-U7
def test_sign_matches_known_hmac_vector() -> None:
    body = b'{"a":1}'
    expected = hmac.new(SECRET.encode(), f"{NOW}.".encode() + body, hashlib.sha256).hexdigest()
    headers = sign(SECRET, body, now=NOW)
    assert headers == {"X-Gatekeeper-Timestamp": str(NOW), "X-Gatekeeper-Signature": f"sha256={expected}"}


# UNIT-U8
def test_verify_accepts_valid_signature() -> None:
    body = b"payload"
    headers = sign(SECRET, body, now=NOW)
    verify(
        SECRET,
        body,
        headers["X-Gatekeeper-Timestamp"],
        headers["X-Gatekeeper-Signature"],
        now=NOW + 10,
        max_age_s=300,
    )


@pytest.mark.parametrize(
    ("timestamp", "signature", "now", "reason"),
    [
        (None, "sha256=" + "0" * 64, NOW, "missing"),
        (str(NOW), None, NOW, "missing"),
        ("abc", "sha256=" + "0" * 64, NOW, "timestamp"),
        (str(NOW), "md5=abc", NOW, "format"),
        (str(NOW), "sha256=" + "0" * 64, NOW, "mismatch"),
        (str(NOW), "VALID", NOW + 301, "expired"),
        (str(NOW), "VALID", NOW - 301, "expired"),
    ],
)
def test_verify_rejects(timestamp: str | None, signature: str | None, now: int, reason: str) -> None:
    body = b"payload"
    if signature == "VALID":
        signature = sign(SECRET, body, now=NOW)["X-Gatekeeper-Signature"]
    with pytest.raises(SignatureError, match=reason):
        verify(SECRET, body, timestamp, signature, now=now, max_age_s=300)


def test_verify_rejects_other_secret_and_changed_body() -> None:
    headers = sign(SECRET, b"payload", now=NOW)
    ts, sig = headers["X-Gatekeeper-Timestamp"], headers["X-Gatekeeper-Signature"]
    with pytest.raises(SignatureError):
        verify("t" * 32, b"payload", ts, sig, now=NOW, max_age_s=300)
    with pytest.raises(SignatureError):
        verify(SECRET, b"payload!", ts, sig, now=NOW, max_age_s=300)
