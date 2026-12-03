"""All SQL of the API (parameterised only, threat T5). Indexes: supabase/migrations, spec api.md §6."""

from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal
from typing import Any

import psycopg

from api.cursor import Cursor
from api.schemas import Build, ChangeSummary, FlakyTest, TestCounts
from gatekeeper.models import Report

Row = Mapping[str, Any]
Connection = psycopg.Connection[dict[str, Any]]

_BUILD_COLUMNS = """
    b.id, b.change_id, b.patchset, b.commit_sha, b.status, b.pylint_score, b.coverage, b.duration_s,
    b.created_at, c.passed, c.failed, c.error, c.skipped
"""

# One row per build: counts come from test_results_build_idx; aggregate without GROUP BY always returns a row.
_TEST_COUNTS_JOIN = """
    left join lateral (
        select count(*) filter (where t.outcome = 'passed')  as passed,
               count(*) filter (where t.outcome = 'failed')  as failed,
               count(*) filter (where t.outcome = 'error')   as error,
               count(*) filter (where t.outcome = 'skipped') as skipped
        from test_results t
        where t.build_id = b.id
    ) c on true
"""

_INSERT_BUILD = """
    insert into builds
        (external_id, change_id, patchset, commit_sha, pylint_score, coverage, duration_s, status)
    values (%(external_id)s, %(change_id)s, %(patchset)s, %(commit_sha)s, %(pylint_score)s, %(coverage)s,
            %(duration_s)s, %(status)s)
    on conflict (external_id) do nothing
    returning id
"""

# COPY is not allowed on tables with RLS; executemany runs in pipeline mode (one round trip per batch).
_INSERT_TEST = """
    insert into test_results (build_id, test_name, outcome, duration_s)
    values (%s, %s, %s, %s)
"""

_LIST_CHANGES = f"""
    with latest as (
        select distinct on (change_id) id, change_id, created_at
        from builds
        order by change_id, created_at desc, id desc
    ), page as (
        select id, created_at from latest
        where %(cursor_t)s::timestamptz is null
           or (created_at, id) < (%(cursor_t)s::timestamptz, %(cursor_id)s::bigint)
        order by created_at desc, id desc
        limit %(limit)s
    )
    select {_BUILD_COLUMNS},
           (select count(*) from builds x where x.change_id = b.change_id) as build_count
    from page p
    join builds b on b.id = p.id
    {_TEST_COUNTS_JOIN}
    order by b.created_at desc, b.id desc
"""  # noqa: S608 - only constant SQL fragments are interpolated; values are bound parameters

_CHANGE_BUILDS = f"""
    select * from (
        select {_BUILD_COLUMNS}
        from builds b
        {_TEST_COUNTS_JOIN}
        where b.change_id = %(change_id)s
        order by b.created_at desc, b.id desc
        limit %(limit)s
    ) recent
    order by created_at asc, id asc
"""  # noqa: S608 - only constant SQL fragments are interpolated; values are bound parameters

# Flaky rule (ADR 0005): same test_name, same commit_sha, >= 1 pass and >= 1 failed/error in the window.
_FLAKY_TESTS = """
    select t.test_name,
           b.commit_sha,
           min(b.change_id) as change_id,
           count(*) filter (where t.outcome = 'passed') as passes,
           count(*) filter (where t.outcome in ('failed', 'error')) as failures,
           max(b.created_at) as last_seen
    from builds b
    join test_results t on t.build_id = b.id
    where b.created_at >= now() - make_interval(days => %(window_days)s)
    group by t.test_name, b.commit_sha
    having count(*) filter (where t.outcome = 'passed') > 0
       and count(*) filter (where t.outcome in ('failed', 'error')) > 0
    order by last_seen desc, t.test_name
    limit %(limit)s
"""


def _number(value: Decimal | float | None) -> float | None:
    return None if value is None else float(value)


def _build(row: Row) -> Build:
    return Build(
        id=str(row["id"]),
        change_id=row["change_id"],
        patchset=row["patchset"],
        commit_sha=row["commit_sha"],
        status=row["status"],
        pylint_score=_number(row["pylint_score"]),
        coverage=_number(row["coverage"]),
        duration_s=float(row["duration_s"]),
        created_at=row["created_at"],
        tests=TestCounts(
            passed=row["passed"], failed=row["failed"], error=row["error"], skipped=row["skipped"]
        ),
    )


def insert_report(conn: Connection, report: Report) -> tuple[int, bool]:
    """Store the build and its tests in one transaction. Returns (build id, created)."""
    build = report.build
    with conn.transaction():
        row = conn.execute(_INSERT_BUILD, build.model_dump(mode="json")).fetchone()
        if row is None:  # external_id already stored: idempotent replay
            existing = conn.execute(
                "select id from builds where external_id = %s", (build.external_id,)
            ).fetchone()
            if existing is None:  # pragma: no cover - concurrent delete; cannot happen without DELETE grant
                raise LookupError("conflicting build vanished")
            return int(existing["id"]), False
        build_id = int(row["id"])
        with conn.cursor() as cur:
            cur.executemany(
                _INSERT_TEST, [(build_id, t.name, t.outcome.value, t.duration_s) for t in report.tests]
            )
    return build_id, True


def list_changes(
    conn: Connection, limit: int, cursor: Cursor | None
) -> tuple[list[ChangeSummary], Cursor | None]:
    """Latest build per change, newest first; fetches limit+1 rows to know whether a next page exists."""
    params = {
        "cursor_t": cursor.created_at if cursor else None,
        "cursor_id": cursor.build_id if cursor else None,
        "limit": limit + 1,
    }
    rows = conn.execute(_LIST_CHANGES, params).fetchall()
    items = [
        ChangeSummary(change_id=row["change_id"], build_count=row["build_count"], latest_build=_build(row))
        for row in rows[:limit]
    ]
    next_cursor = None
    if len(rows) > limit:
        last = rows[limit - 1]
        created_at: datetime = last["created_at"]
        next_cursor = Cursor(created_at=created_at, build_id=int(last["id"]))
    return items, next_cursor


def list_change_builds(conn: Connection, change_id: str, limit: int) -> list[Build]:
    """The latest ``limit`` builds of a change in chronological order."""
    rows = conn.execute(_CHANGE_BUILDS, {"change_id": change_id, "limit": limit}).fetchall()
    return [_build(row) for row in rows]


def list_flaky_tests(conn: Connection, window_days: int, limit: int) -> list[FlakyTest]:
    rows = conn.execute(_FLAKY_TESTS, {"window_days": window_days, "limit": limit}).fetchall()
    return [FlakyTest.model_validate(dict(row)) for row in rows]
