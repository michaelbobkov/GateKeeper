"""Shared fixtures.

Test database (spec api.md §10): a fresh database ``gk_<random>_test`` per session, created on the server
from ``TEST_DATABASE_ADMIN_URL`` (``.env.test``) or in a postgres:17.12-alpine testcontainer. The schema
comes from ``supabase/migrations/*.sql`` - the same files production uses.
"""

from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit, urlunsplit

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg import sql

from api.app import create_app
from api.config import ApiSettings, AppEnv
from gatekeeper.signing import sign
from tests.settings import TestEnvSettings

ROOT = Path(__file__).resolve().parent.parent
MIGRATIONS = sorted((ROOT / "supabase" / "migrations").glob("*.sql"))
POSTGRES_IMAGE = "postgres:17.12-alpine"
SUPABASE_BASE_ROLES = ("anon", "authenticated", "service_role")

HMAC_SECRET = "test-hmac-secret-0123456789abcdef-0123456789"
FORWARD_TOKEN = "test-forward-token-0123456789abcdef-012345"
CHANGE_A = "I" + "a" * 40
CHANGE_B = "I" + "b" * 40
SHA_1 = "1" * 40
SHA_2 = "2" * 40


@dataclass(frozen=True)
class TestDatabase:
    __test__ = False

    admin_url: str  # superuser connection to the test database
    app_url: str  # login role that only has gatekeeper_api


def _with_db(url: str, dbname: str) -> str:
    return urlunsplit(urlsplit(url)._replace(path=f"/{dbname}"))


def _with_user(url: str, user: str, password: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname or "localhost"
    netloc = f"{quote(user)}:{quote(password, safe='')}@{host}" + (f":{parts.port}" if parts.port else "")
    return urlunsplit(parts._replace(netloc=netloc))


@pytest.fixture(scope="session")
def pg_server_admin_url() -> Iterator[str]:
    configured = TestEnvSettings().test_database_admin_url
    if configured is not None and configured.get_secret_value():
        yield configured.get_secret_value()
        return
    from testcontainers.community.postgres import PostgresContainer  # noqa: PLC0415 - only when Docker is used

    with PostgresContainer(POSTGRES_IMAGE, driver=None) as container:
        yield container.get_connection_url()


@pytest.fixture(scope="session")
def test_database(pg_server_admin_url: str) -> Iterator[TestDatabase]:
    suffix = secrets.token_hex(4)
    dbname = f"gk_{suffix}_test"
    app_user = f"gk_app_{suffix}"
    app_password = secrets.token_urlsafe(24)

    with psycopg.connect(pg_server_admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("create database {}").format(sql.Identifier(dbname)))
        for role in (*SUPABASE_BASE_ROLES, "gatekeeper_api"):
            exists = admin.execute("select 1 from pg_roles where rolname = %s", (role,)).fetchone()
            if not exists:
                admin.execute(sql.SQL("create role {} nologin").format(sql.Identifier(role)))
        admin.execute(
            sql.SQL("create role {} login password {}").format(
                sql.Identifier(app_user), sql.Literal(app_password)
            )
        )

    db_admin_url = _with_db(pg_server_admin_url, dbname)
    with psycopg.connect(db_admin_url, autocommit=True) as conn:
        for migration in MIGRATIONS:
            conn.execute(migration.read_text(encoding="utf-8").encode())
        conn.execute(sql.SQL("grant gatekeeper_api to {}").format(sql.Identifier(app_user)))

    try:
        yield TestDatabase(admin_url=db_admin_url, app_url=_with_user(db_admin_url, app_user, app_password))
    finally:
        with psycopg.connect(pg_server_admin_url, autocommit=True) as admin:
            admin.execute(sql.SQL("drop database if exists {} with (force)").format(sql.Identifier(dbname)))
            admin.execute(sql.SQL("drop role if exists {}").format(sql.Identifier(app_user)))


@pytest.fixture
def db(test_database: TestDatabase) -> TestDatabase:
    """Integration tests: empty tables before each test."""
    with psycopg.connect(test_database.admin_url, autocommit=True) as conn:
        conn.execute("truncate public.test_results, public.builds restart identity cascade")
    return test_database


def make_settings(
    database_url: str = "postgresql://nobody:x@127.0.0.1:1/gk_unused_test", **overrides: Any
) -> ApiSettings:
    values: dict[str, Any] = {
        "app_env": AppEnv.TEST,
        "database_url": database_url,
        "report_hmac_secret": HMAC_SECRET,
        "worker_forward_token": FORWARD_TOKEN,
        "db_connect_timeout_s": 2,
    }
    values.update(overrides)
    return ApiSettings(_env_file=None, **values)


@pytest.fixture
def client_factory() -> Callable[..., TestClient]:
    def factory(**overrides: Any) -> TestClient:
        return TestClient(create_app(make_settings(**overrides)), raise_server_exceptions=False)

    return factory


@pytest.fixture
def offline_client(client_factory: Callable[..., TestClient]) -> TestClient:
    """App whose database is unreachable: for tests that must be decided before any DB access."""
    return client_factory()


@pytest.fixture
def client(db: TestDatabase, client_factory: Callable[..., TestClient]) -> TestClient:
    return client_factory(database_url=db.app_url)


def report_dict(
    *,
    external_id: str = "gatekeeper-1",
    change_id: str = CHANGE_A,
    patchset: int = 1,
    commit_sha: str = SHA_1,
    status: str = "passed",
    pylint_score: float | None = 9.5,
    coverage: float | None = 85.0,
    tests: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "schema_version": 1,
        "build": {
            "external_id": external_id,
            "change_id": change_id,
            "patchset": patchset,
            "commit_sha": commit_sha,
            "status": status,
            "pylint_score": pylint_score,
            "coverage": coverage,
            "duration_s": 42.5,
        },
        "tests": tests
        if tests is not None
        else [
            {"name": "tests.unit.test_a::test_ok", "outcome": "passed", "duration_s": 0.01},
            {"name": "tests.unit.test_a::test_skip", "outcome": "skipped", "duration_s": 0.0},
        ],
    }


def signed_headers(body: bytes, *, secret: str = HMAC_SECRET, now: int | None = None) -> dict[str, str]:
    headers = sign(secret, body, now=int(time.time()) if now is None else now)
    headers["X-Gatekeeper-Forward-Token"] = FORWARD_TOKEN
    headers["Content-Type"] = "application/json"
    return headers


def post_report(client: TestClient, report: dict[str, Any], **sign_kwargs: Any) -> Any:
    body = json.dumps(report).encode()
    return client.post("/v1/reports", content=body, headers=signed_headers(body, **sign_kwargs))


def auth() -> dict[str, str]:
    return {"X-Gatekeeper-Forward-Token": FORWARD_TOKEN}
