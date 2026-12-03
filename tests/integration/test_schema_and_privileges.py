"""INT-A7 (schema from migrations), SEC-D1 and SEC-D2 (least privilege, RLS)."""

import psycopg
import pytest
from psycopg import errors

from tests.conftest import TestDatabase

pytestmark = pytest.mark.integration


# INT-A7
def test_migrations_create_expected_schema(db: TestDatabase) -> None:
    with psycopg.connect(db.admin_url) as conn:
        tables = {
            row[0]: row[1]
            for row in conn.execute(
                "select relname, relrowsecurity and relforcerowsecurity from pg_class "
                "where relnamespace = 'public'::regnamespace and relkind = 'r'"
            )
        }
        indexes = {
            row[0] for row in conn.execute("select indexname from pg_indexes where schemaname = 'public'")
        }
    assert tables == {"builds": True, "test_results": True}
    assert {"builds_change_created_idx", "builds_created_idx", "test_results_build_idx"} <= indexes


def _insert_build(conn: psycopg.Connection) -> None:
    conn.execute(
        "insert into builds (external_id, change_id, patchset, commit_sha, duration_s, status) "
        "values ('x', %s, 1, %s, 1, 'passed')",
        ("I" + "c" * 40, "c" * 40),
    )


# SEC-D1
@pytest.mark.parametrize(
    "statement",
    [
        "update builds set status = 'failed'",
        "delete from builds",
        "truncate builds",
        "drop table test_results",
        "create table evil (id int)",
        "alter table builds disable row level security",
    ],
)
def test_api_role_cannot_modify_or_ddl(db: TestDatabase, statement: str) -> None:
    with psycopg.connect(db.app_url) as conn:
        _insert_build(conn)  # SELECT + INSERT are allowed
        conn.commit()
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute(statement)


# SEC-D2
@pytest.mark.parametrize("role", ["anon", "authenticated"])
def test_supabase_client_roles_cannot_read(db: TestDatabase, role: str) -> None:
    with psycopg.connect(db.admin_url) as conn:
        conn.execute(f"set role {role}")
        with pytest.raises(errors.InsufficientPrivilege):
            conn.execute("select * from builds")
