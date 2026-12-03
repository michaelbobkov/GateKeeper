"""SEC-A1..SEC-A13: decided before (or without) any database access."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from pydantic import ValidationError

from api.observability import init_sentry
from gatekeeper.constants import FORWARD_TOKEN_HEADER, SIGNATURE_HEADER
from tests.conftest import FORWARD_TOKEN, HMAC_SECRET, auth, make_settings, report_dict, signed_headers

READ_ROUTES = ["/v1/changes", f"/v1/changes/I{'a' * 40}/builds", "/v1/flaky-tests"]


def assert_problem(response: Any, status: int) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    problem: dict[str, Any] = response.json()
    assert problem["status"] == status
    assert problem["type"].startswith("urn:gatekeeper:problem:")
    assert problem["trace_id"]
    return problem


def body_of(report: dict[str, Any] | None = None) -> bytes:
    return json.dumps(report or report_dict()).encode()


# SEC-A1
def test_missing_signature_is_401(offline_client: TestClient) -> None:
    response = offline_client.post("/v1/reports", content=body_of(), headers=auth())
    assert_problem(response, 401)


def test_wrong_secret_is_401(offline_client: TestClient) -> None:
    body = body_of()
    response = offline_client.post("/v1/reports", content=body, headers=signed_headers(body, secret="x" * 40))
    assert_problem(response, 401)


# SEC-A2
def test_tampered_body_is_401(offline_client: TestClient) -> None:
    body = body_of()
    headers = signed_headers(body)
    tampered = body_of(report_dict(status="failed"))
    assert_problem(offline_client.post("/v1/reports", content=tampered, headers=headers), 401)


# SEC-A3
@pytest.mark.parametrize("skew", [-301, 301])
def test_stale_or_future_timestamp_is_401(offline_client: TestClient, skew: int) -> None:
    body = body_of()
    headers = signed_headers(body, now=int(time.time()) + skew)
    assert_problem(offline_client.post("/v1/reports", content=body, headers=headers), 401)


# SEC-A4
@pytest.mark.parametrize("token", [None, "", "wrong-token", FORWARD_TOKEN + "x"])
@pytest.mark.parametrize("path", READ_ROUTES)
def test_reads_need_forward_token(offline_client: TestClient, path: str, token: str | None) -> None:
    headers = {} if token is None else {"X-Gatekeeper-Forward-Token": token}
    assert_problem(offline_client.get(path, headers=headers), 401)


def test_ingest_needs_forward_token(offline_client: TestClient) -> None:
    body = body_of()
    headers = signed_headers(body)
    del headers["X-Gatekeeper-Forward-Token"]
    assert_problem(offline_client.post("/v1/reports", content=body, headers=headers), 401)


def test_healthz_is_open(offline_client: TestClient) -> None:
    response = offline_client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


# SEC-A5
@pytest.mark.parametrize(
    "change_id", ["Iaaaa' OR '1'='1", "I" + "a" * 39 + ";", "../../etc/passwd", "I" + "A" * 40]
)
def test_injection_like_change_id_is_422(offline_client: TestClient, change_id: str) -> None:
    response = offline_client.get(f"/v1/changes/{change_id}/builds", headers=auth())
    assert response.status_code in {404, 422}
    assert response.status_code != 500


# SEC-A6
@pytest.mark.parametrize("cursor", ["not-base64!!", "eyJ0IjoxfQ", "eyJ0IjogIngiLCAiaWQiOiAxfQ", "a" * 201])
def test_malformed_cursor_is_400(offline_client: TestClient, cursor: str) -> None:
    response = offline_client.get("/v1/changes", params={"cursor": cursor}, headers=auth())
    assert response.status_code in {400, 422}


@pytest.mark.parametrize("limit", [0, 101, -1, "abc"])
def test_out_of_range_limit_is_422(offline_client: TestClient, limit: int | str) -> None:
    assert_problem(offline_client.get("/v1/changes", params={"limit": limit}, headers=auth()), 422)


# SEC-A7
def test_oversized_body_is_413(client_factory: Callable[..., TestClient]) -> None:
    client = client_factory(max_report_bytes=2048)
    big = report_dict(
        tests=[{"name": f"t{i}" * 20, "outcome": "passed", "duration_s": 0} for i in range(100)]
    )
    body = body_of(big)
    assert len(body) > 2048
    assert_problem(client.post("/v1/reports", content=body, headers=signed_headers(body)), 413)


def test_too_many_tests_is_422(client_factory: Callable[..., TestClient]) -> None:
    client = client_factory(max_tests_per_report=3)
    report = report_dict(tests=[{"name": f"t{i}", "outcome": "passed", "duration_s": 0} for i in range(4)])
    body = body_of(report)
    assert_problem(client.post("/v1/reports", content=body, headers=signed_headers(body)), 422)


# SEC-A8
def test_unhandled_error_is_generic_500(offline_client: TestClient) -> None:
    # The database is unreachable: a valid request must fail closed without leaking internals.
    response = offline_client.get("/v1/flaky-tests", headers=auth())
    problem = assert_problem(response, 500)
    text = response.text.lower()
    for leak in ("traceback", "psycopg", "127.0.0.1", "password", "operationalerror"):
        assert leak not in text
    assert problem["title"] == "Internal Server Error"
    assert response.headers["x-request-id"] == problem["trace_id"]


# SEC-A9
@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_docs_disabled_by_default(offline_client: TestClient, path: str) -> None:
    assert offline_client.get(path).status_code == 404


def test_docs_can_be_enabled_outside_prod(client_factory: Callable[..., TestClient]) -> None:
    assert client_factory(api_docs_enabled=True).get("/openapi.json").status_code == 200


def test_security_headers(offline_client: TestClient) -> None:
    headers = offline_client.get("/healthz").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store"
    assert "default-src 'none'" in headers["content-security-policy"]
    assert headers["x-request-id"]


def test_request_id_is_propagated(offline_client: TestClient) -> None:
    response = offline_client.get("/healthz", headers={"X-Request-Id": "8f00aa-AMS"})
    assert response.headers["x-request-id"] == "8f00aa-AMS"
    hostile = offline_client.get("/healthz", headers={"X-Request-Id": "x" * 500})
    assert hostile.headers["x-request-id"] != "x" * 500


# SEC-A10
def test_unknown_fields_are_422(offline_client: TestClient) -> None:
    report = report_dict()
    report["build"]["id"] = 1
    body = body_of(report)
    problem = assert_problem(
        offline_client.post("/v1/reports", content=body, headers=signed_headers(body)), 422
    )
    assert "errors" in problem


def test_invalid_json_is_400(offline_client: TestClient) -> None:
    body = b"{not json"
    assert_problem(offline_client.post("/v1/reports", content=body, headers=signed_headers(body)), 400)


# SEC-A11
@pytest.mark.parametrize(
    "overrides",
    [
        {"report_hmac_secret": "short"},
        {"worker_forward_token": "short"},
        {"database_url": "postgresql://u:p@localhost/gatekeeper"},  # not a *_test DB in test env
        {"database_url": "mysql://u:p@localhost/x_test"},
        {"signature_max_age_s": 0},
    ],
)
def test_settings_fail_fast(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_settings(**overrides)


def test_settings_require_secrets(monkeypatch: pytest.MonkeyPatch, tmp_path: Any) -> None:
    from api.config import ApiSettings  # noqa: PLC0415

    monkeypatch.chdir(tmp_path)
    for name in ("APP_ENV", "DATABASE_URL", "REPORT_HMAC_SECRET", "WORKER_FORWARD_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError):
        ApiSettings()


def test_secrets_not_in_settings_repr() -> None:
    settings = make_settings()
    assert HMAC_SECRET not in repr(settings)
    assert FORWARD_TOKEN not in repr(settings)


# SEC-A12
def test_diagnostics_disabled_by_default(offline_client: TestClient) -> None:
    assert_problem(offline_client.post("/v1/diagnostics/sentry-error", headers=auth()), 404)


def test_diagnostics_raises_when_enabled(client_factory: Callable[..., TestClient]) -> None:
    client = client_factory(diagnostics_enabled=True)
    assert_problem(client.post("/v1/diagnostics/sentry-error", headers=auth()), 500)
    assert_problem(client.post("/v1/diagnostics/sentry-error"), 401)


def test_unknown_route_and_method(offline_client: TestClient) -> None:
    assert_problem(offline_client.get("/v1/nope", headers=auth()), 404)
    assert_problem(offline_client.delete("/v1/changes", headers=auth()), 405)


# SEC-A13
def test_sentry_collects_no_pii_bodies_or_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: captured.update(kwargs))
    init_sentry(make_settings(sentry_dsn="https://key@o0.ingest.sentry.io/0"))
    collection = captured["data_collection"]
    assert collection["user_info"] is False
    assert collection["http_bodies"] == []
    assert collection["cookies"] == {"mode": "off"}
    # signing.verify() holds the HMAC secret in a local variable
    assert collection["stack_frame_variables"] is False
    headers = collection["http_headers"]["request"]
    assert headers["mode"] == "allowlist"
    allowed = {term.lower() for term in headers["terms"]}
    assert not allowed & {"authorization", "cookie", FORWARD_TOKEN_HEADER.lower(), SIGNATURE_HEADER.lower()}


def test_sentry_is_off_without_dsn(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(sentry_sdk, "init", lambda **kwargs: calls.append(kwargs))
    init_sentry(make_settings())
    assert calls == []
