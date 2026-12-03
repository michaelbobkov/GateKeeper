"""INT-A1..INT-A6, PERF-A1: API against a real Postgres built from the migrations."""

from __future__ import annotations

import logging
import time
from datetime import UTC, datetime, timedelta
from typing import Any

import psycopg
import pytest
from fastapi.testclient import TestClient

from tests.conftest import CHANGE_A, CHANGE_B, SHA_1, SHA_2, TestDatabase, auth, post_report, report_dict

pytestmark = pytest.mark.integration


def counts(db: TestDatabase) -> tuple[int, int]:
    with psycopg.connect(db.admin_url) as conn:
        builds = conn.execute("select count(*) from builds").fetchone()
        tests = conn.execute("select count(*) from test_results").fetchone()
    assert builds is not None
    assert tests is not None
    return builds[0], tests[0]


def set_created_at(db: TestDatabase, build_id: str, when: datetime) -> None:
    with psycopg.connect(db.admin_url, autocommit=True) as conn:
        conn.execute("update builds set created_at = %s where id = %s", (when, int(build_id)))


def ingest(client: TestClient, **kwargs: Any) -> str:
    response = post_report(client, report_dict(**kwargs))
    assert response.status_code == 201, response.text
    build_id: str = response.json()["build_id"]
    return build_id


# INT-A1
def test_ingest_stores_build_and_tests(
    client: TestClient, db: TestDatabase, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="gatekeeper.api"):
        response = post_report(client, report_dict())
    assert response.status_code == 201
    body = response.json()
    assert body["created"] is True
    assert body["build_id"].isdigit()
    assert counts(db) == (1, 2)
    ingest_logs = [r for r in caplog.records if r.getMessage() == "report_ingested"]
    assert len(ingest_logs) == 1
    assert getattr(ingest_logs[0], "external_id", None) == "gatekeeper-1"


# INT-A2
def test_same_external_id_is_idempotent(client: TestClient, db: TestDatabase) -> None:
    first = post_report(client, report_dict())
    second = post_report(client, report_dict(status="failed"))
    assert second.status_code == 200
    assert second.json() == {"build_id": first.json()["build_id"], "created": False}
    assert counts(db) == (1, 2)


# INT-A3
def test_changes_list_latest_build_per_change_newest_first(client: TestClient, db: TestDatabase) -> None:
    now = datetime.now(UTC)
    a1 = ingest(client, external_id="a-1", change_id=CHANGE_A, pylint_score=8.0)
    a2 = ingest(client, external_id="a-2", change_id=CHANGE_A, patchset=2, pylint_score=9.1)
    b1 = ingest(client, external_id="b-1", change_id=CHANGE_B, status="failed")
    set_created_at(db, a1, now - timedelta(hours=3))
    set_created_at(db, a2, now - timedelta(hours=1))
    set_created_at(db, b1, now - timedelta(hours=2))

    response = client.get("/v1/changes", headers=auth())
    assert response.status_code == 200
    page = response.json()
    assert [item["change_id"] for item in page["items"]] == [CHANGE_A, CHANGE_B]
    first = page["items"][0]
    assert first["build_count"] == 2
    assert first["latest_build"]["id"] == a2
    assert first["latest_build"]["pylint_score"] == pytest.approx(9.1)
    assert first["latest_build"]["tests"] == {"passed": 1, "failed": 0, "error": 0, "skipped": 1}
    assert page["next_cursor"] is None


def test_changes_list_cursor_pagination(client: TestClient, db: TestDatabase) -> None:
    base = datetime.now(UTC)
    for i in range(5):
        build_id = ingest(client, external_id=f"c-{i}", change_id="I" + f"{i}" * 40)
        set_created_at(db, build_id, base - timedelta(minutes=i))

    seen: list[str] = []
    cursor: str | None = None
    for _ in range(3):
        params: dict[str, str | int] = {"limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = client.get("/v1/changes", params=params, headers=auth()).json()
        seen.extend(item["change_id"] for item in page["items"])
        cursor = page["next_cursor"]
    assert seen == ["I" + f"{i}" * 40 for i in range(5)]
    assert cursor is None


# INT-A5
def test_change_builds_trend_is_chronological(client: TestClient, db: TestDatabase) -> None:
    now = datetime.now(UTC)
    older = ingest(
        client,
        external_id="t-1",
        coverage=70.0,
        tests=[{"name": "m::a", "outcome": "failed", "duration_s": 0.1}],
    )
    newer = ingest(client, external_id="t-2", patchset=2, coverage=81.25)
    set_created_at(db, older, now - timedelta(days=1))
    set_created_at(db, newer, now)

    response = client.get(f"/v1/changes/{CHANGE_A}/builds", headers=auth())
    assert response.status_code == 200
    data = response.json()
    assert data["change_id"] == CHANGE_A
    assert [b["id"] for b in data["items"]] == [older, newer]
    assert data["items"][0]["tests"]["failed"] == 1
    assert data["items"][1]["coverage"] == pytest.approx(81.25)
    assert data["items"][1]["created_at"].endswith(("Z", "+00:00"))


def test_change_builds_limit_keeps_latest(client: TestClient, db: TestDatabase) -> None:
    now = datetime.now(UTC)
    ids = [ingest(client, external_id=f"l-{i}", patchset=i + 1) for i in range(3)]
    for offset, build_id in enumerate(ids):
        set_created_at(db, build_id, now - timedelta(minutes=10 - offset))
    data = client.get(f"/v1/changes/{CHANGE_A}/builds", params={"limit": 2}, headers=auth()).json()
    assert [b["id"] for b in data["items"]] == ids[1:]


def test_unknown_change_is_404(client: TestClient) -> None:
    response = client.get(f"/v1/changes/{CHANGE_B}/builds", headers=auth())
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")


# INT-A6
def test_flaky_rule(client: TestClient, db: TestDatabase) -> None:
    def run(ext: str, sha: str, outcomes: dict[str, str], change: str = CHANGE_A) -> str:
        tests = [{"name": name, "outcome": outcome, "duration_s": 0.1} for name, outcome in outcomes.items()]
        return ingest(client, external_id=ext, commit_sha=sha, change_id=change, tests=tests)

    run(
        "f-1",
        SHA_1,
        {"m::flaky": "passed", "m::stable": "passed", "m::skipper": "skipped", "m::err": "passed"},
    )
    run(
        "f-2", SHA_1, {"m::flaky": "failed", "m::stable": "passed", "m::skipper": "passed", "m::err": "error"}
    )
    # same test name failing on a different commit is a real failure, not flakiness
    run("f-3", SHA_2, {"m::moved": "passed"}, change=CHANGE_B)
    run("f-4", "3" * 40, {"m::moved": "failed"}, change=CHANGE_B)
    old = run("f-5", "4" * 40, {"m::old": "passed"})
    old2 = run("f-6", "4" * 40, {"m::old": "failed"})
    for build_id in (old, old2):
        set_created_at(db, build_id, datetime.now(UTC) - timedelta(days=31))

    response = client.get("/v1/flaky-tests", headers=auth())
    assert response.status_code == 200
    data = response.json()
    assert data["window_days"] == 30
    by_name = {item["test_name"]: item for item in data["items"]}
    assert set(by_name) == {"m::flaky", "m::err"}
    assert by_name["m::flaky"] == {
        "test_name": "m::flaky",
        "commit_sha": SHA_1,
        "change_id": CHANGE_A,
        "passes": 1,
        "failures": 1,
        "last_seen": by_name["m::flaky"]["last_seen"],
    }


# PERF-A1
@pytest.mark.perf
def test_ingest_2000_tests_is_fast(client: TestClient, db: TestDatabase) -> None:
    tests = [{"name": f"tests.perf::test_{i}", "outcome": "passed", "duration_s": 0.001} for i in range(2000)]
    started = time.perf_counter()
    response = post_report(client, report_dict(tests=tests))
    elapsed = time.perf_counter() - started
    assert response.status_code == 201
    assert counts(db) == (1, 2000)
    assert elapsed < 2.0
