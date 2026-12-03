# ADR 0003: Raw SQL with psycopg, Supabase SQL migrations

Date: 2026-12-03. Status: accepted.

## Decision

- Data access: psycopg 3 with parameterised SQL in one module (`api/repository.py`). Four queries and
  two inserts do not justify an ORM. `COPY`/`executemany` for test results.
- Migrations: plain SQL files in `supabase/migrations/`, applied with the Supabase CLI
  (`supabase db push`) to staging/prod. This is the ready-made tool for the chosen database; Alembic
  would duplicate it.
- Tests apply **the same files** in filename order to a fresh `*_test` database (testcontainers or an
  external admin URL). No `create_all`. A test checks that the expected tables, indexes and RLS flags
  exist after migration.
- The API connects through the Supabase pooler (transaction mode, port 6543) with
  `prepare_threshold=None`, one connection per request, as a login role granted `gatekeeper_api`.

## Alternatives

SQLAlchemy + Alembic: more dependencies and a second migration system next to Supabase's.

## Consequences

Supabase base roles (`anon`, `authenticated`, `service_role`) do not exist in plain Postgres; the test
fixture creates them as `NOLOGIN` stubs before applying migrations.
