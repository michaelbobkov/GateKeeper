# Service: api

## 1. Purpose

FastAPI application deployed as a Vercel Function. It:

- accepts signed build reports forwarded by the Worker (`POST /v1/reports`), re-verifies the HMAC,
  validates the payload and stores one `builds` row plus its `test_results` rows in one transaction;
- serves read endpoints for the dashboard: changes list, per-change build trend, flaky tests;
- reports errors, traces and logs to Sentry.

It does **not**: parse XML, run lint/tests, authenticate users, update or delete data, call other
services except Sentry.

## 2. Connections

| Direction | Service | Protocol | Purpose | Sync | Auth |
|---|---|---|---|---|---|
| inbound | worker | HTTPS REST | all `/v1/*` traffic | sync | `X-Gatekeeper-Forward-Token`; ingest also HMAC |
| inbound | Vercel platform | HTTPS | `GET /healthz` | sync | none |
| outbound | database (Supabase Postgres) | Postgres wire, TLS | storage | sync | login role granted `gatekeeper_api` |
| outbound | Sentry | HTTPS (SDK) | errors, traces, logs | async | DSN |

```mermaid
graph LR
  Worker -->|HTTPS + forward token| API[api]
  API -->|SQL/TLS| DB[(Postgres)]
  API -->|SDK| Sentry
```

## 3. Technologies and libraries

| Name | Version | Why | Checked |
|---|---|---|---|
| fastapi | 0.165.0 | HTTP framework, Vercel preset | 2026-12-03, PyPI JSON API; `uv.lock` |
| pydantic / pydantic-settings | 2.14.4 / 2.16.4 | validation, typed config | same |
| psycopg[binary] | 3.3.9 | Postgres driver, parameterised SQL | same |
| sentry-sdk | 3.0.2 | monitoring (auto FastAPI integration) | same |

Why no others: HMAC/JSON/logging come from the standard library; no ORM (ADR 0003); no cache/queue
(ADR 0001). Shared code (`gatekeeper.models`, `gatekeeper.signing`) is reused from the uploader.

## 4. Project structure

```text
api/
  main.py          # create_app(): wiring of routes, middleware, error handlers, Sentry; `app` for Vercel
  config.py        # ApiSettings (pydantic-settings) - the only place that reads env
  routes.py        # HTTP handlers: validation + mapping only
  schemas.py       # response DTOs (explicit fields)
  security.py      # forward-token dependency, signature check on raw body
  repository.py    # all SQL (psycopg), no business rules in handlers
  db.py            # connection factory (timeouts, TLS, pooler-safe)
  errors.py        # RFC 9457 problem responses + exception handlers
  cursor.py        # opaque keyset cursor encode/decode
  observability.py # JSON logging, request/trace id middleware, security headers, Sentry init
  openapi.yaml     # contract (source of truth)
gatekeeper/models.py, gatekeeper/signing.py  # shared with uploader
supabase/migrations/*.sql                     # schema (section 6)
tests/{unit,integration,contract,security}/   # section 10
```

## 5. API

Contract: [`api/openapi.yaml`](../../../api/openapi.yaml) (OpenAPI 3.1). Version `v1`.
Deprecation policy: see SPEC §5.

| Type | Method and path | Auth | Input | Output | Errors | Idempotent | Rate limit (Worker) |
|---|---|---|---|---|---|---|---|
| REST | `GET /healthz` | none | – | `{"status":"ok"}` | – | yes | n/a |
| REST | `POST /v1/reports` | token + HMAC | `Report` (≤ 1 MiB, ≤ 20 000 tests) | 201/200 `IngestResult` | 400, 401, 413, 422, 500 | yes, key = `build.external_id` | 30/min/IP |
| REST | `GET /v1/changes?limit&cursor` | token | limit 1–100 (20), cursor | `ChangePage` | 400, 401, 422 | yes | 300/min/IP |
| REST | `GET /v1/changes/{change_id}/builds?limit` | token | change id `^I[0-9a-f]{40}$`, limit 1–200 (100) | `ChangeBuilds` | 401, 404, 422 | yes | 300/min/IP |
| REST | `GET /v1/flaky-tests?limit` | token | limit 1–200 (50) | `FlakyTests` | 401, 422 | yes | 300/min/IP |
| REST | `POST /v1/diagnostics/sentry-error` | token | – | always 500 (sends Sentry event) | 401, 404 when disabled | n/a | not routed by Worker |

Rules:
- Order of checks on ingest: forward token → body size → signature + timestamp → JSON + schema.
  Any failure before schema validation returns 401/413 without parsing the body.
- Error bodies: `application/problem+json`, `type` = `urn:gatekeeper:problem:<slug>`.
- Response headers: `X-Request-Id`, `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
  `Cache-Control: no-store`, `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'`.
- `/docs`, `/redoc`, `/openapi.json` are off unless `API_DOCS_ENABLED=true` (never in prod).
- Cursor: opaque base64url of `{"t": <created_at ISO>, "id": <build id>}`; invalid → 400.
- Idempotency: `INSERT ... ON CONFLICT (external_id) DO NOTHING`; on conflict return the existing id
  with 200 and `created=false` (first write wins).

## 6. Data model

Migration: `supabase/migrations/20261203000000_init.sql`.

`public.builds`

| Column | Type | Constraint |
|---|---|---|
| id | bigint identity PK | |
| external_id | text | unique, 1–200 chars, Jenkins `BUILD_TAG` |
| change_id | text | `^I[0-9a-f]{40}$` |
| patchset | integer | 1–100000 |
| commit_sha | text | `^[0-9a-f]{40}$` |
| pylint_score | numeric(4,2) null | 0–10 |
| coverage | numeric(5,2) null | 0–100 |
| duration_s | double precision | 0–86400 |
| status | text | `passed` / `failed` |
| created_at | timestamptz | default `now()` |

`public.test_results`

| Column | Type | Constraint |
|---|---|---|
| id | bigint identity PK | |
| build_id | bigint | FK → builds(id) ON DELETE CASCADE |
| test_name | text | 1–1000 chars |
| outcome | text | `passed` / `failed` / `error` / `skipped` |
| duration_s | double precision | 0–86400 |

Indexes (each for a query):
- `builds_change_created_idx (change_id, created_at desc, id desc)` – trend, latest build per change.
- `builds_created_idx (created_at desc, id desc)` – changes list keyset pagination, flaky window.
- `test_results_build_idx (build_id)` – FK join, counts per build.

Security: RLS enabled and forced on both tables; policies allow SELECT and INSERT only to role
`gatekeeper_api`; all privileges revoked from `anon`, `authenticated`, `public`. The login user is
created manually (password is a secret) and granted `gatekeeper_api` (README §Supabase).

Retention: builds older than 365 days may be deleted by an operator job (`delete from builds where
created_at < now() - interval '365 days'`, cascades). Not exposed through the API.

Data classification: no PII. Test names and change IDs are internal metadata.

## 7. Configuration

| Variable | Type | Required | Example / default |
|---|---|---|---|
| `APP_ENV` | `local`/`test`/`staging`/`prod` | yes | `local` |
| `DATABASE_URL` | Postgres DSN (secret) | yes | `postgresql://gatekeeper_app:***@host:6543/postgres?sslmode=require` |
| `REPORT_HMAC_SECRET` | secret, ≥ 32 chars | yes | – |
| `WORKER_FORWARD_TOKEN` | secret, ≥ 32 chars | yes | – |
| `SIGNATURE_MAX_AGE_S` | int 30–3600 | no | 300 |
| `MAX_REPORT_BYTES` | int | no | 1048576 |
| `MAX_TESTS_PER_REPORT` | int | no | 20000 |
| `FLAKY_WINDOW_DAYS` | int 1–365 | no | 30 |
| `DB_CONNECT_TIMEOUT_S` | int | no | 5 |
| `DB_STATEMENT_TIMEOUT_MS` | int | no | 5000 |
| `API_DOCS_ENABLED` | bool | no | false |
| `DIAGNOSTICS_ENABLED` | bool | no | false |
| `SENTRY_DSN` | URL (secret-ish) | no | empty = Sentry off |
| `SENTRY_TRACES_SAMPLE_RATE` | float 0–1 | no | 0.1 |
| `LOG_LEVEL` | str | no | `INFO` |

When `APP_ENV=test`, the database name in `DATABASE_URL` must end with `_test`, otherwise start-up fails.

## 8. Security

See [threat-model.md](../threat-model.md) T1–T5, T7, T9–T11, T13, T16, T17. Summary: deny by default
(token on all `/v1`), HMAC re-check, strict pydantic models (`extra="forbid"`), parameterised SQL,
size limits, generic errors, least-privilege DB role with RLS, docs/diagnostics disabled by default,
Sentry `data_collection` restricted (no user info, bodies, cookies, query strings or stack-frame locals;
request headers allow-listed in `gatekeeper.constants.SENTRY_REQUEST_HEADERS`), secrets as `SecretStr` (never logged).

## 9. Performance

- Ingest: one transaction, `executemany` with `returning` disabled for test rows (psycopg pipelines
  `executemany`), 2 000 tests < 800 ms p95 target.
- Changes list: `DISTINCT ON (change_id)` over `builds_change_created_idx` + keyset on
  `(created_at, id)`; test counts via `LEFT JOIN LATERAL` on `test_results_build_idx` for at most 100 rows.
- Flaky: aggregation limited to the window via `builds_created_idx`.
- Connections: Supabase pooler (transaction mode), `prepare_threshold=None`, connect timeout 5 s,
  `statement_timeout` 5 s.
- No application cache; responses carry `Cache-Control: no-store` (data changes on every build).

## 10. Tests

Test DB: fresh database `gk_<random>_test` created per test session on the server given by
`TEST_DATABASE_ADMIN_URL` (`.env.test`) or, if unset, in a `postgres:17.12-alpine` testcontainer.
Schema = `supabase/migrations/*.sql` applied in order (no `create_all`). Supabase base roles are
created as stubs. Each test truncates tables (`TRUNCATE ... RESTART IDENTITY CASCADE`) before running.
The API in tests connects as a login role granted only `gatekeeper_api`, so privileges are tested too.

| ID | Level | Checks | Requirement | Status |
|---|---|---|---|---|
| INT-A1 | integration | valid report → 201, rows stored, ingest log line | ingest | green |
| INT-A2 | integration | same `external_id` again → 200, `created=false`, no new rows | idempotency, T3 | green |
| INT-A3 | integration | changes list newest first, latest build per change, cursor pages | changes list | green |
| INT-A5 | integration | trend chronological, test counts; unknown change → 404 | trend | green |
| INT-A6 | integration | flaky rule: pass+fail/error same commit listed; pass-only, different commits, skipped, outside window not listed | flaky rule | green |
| INT-A7 | integration | migrations create tables, indexes, RLS forced | schema sync | green |
| PERF-A1 | integration | ingest of 2 000 tests < 2 s in test env (smoke) | NFR ingest | green |
| CON-A1 | contract | routes and methods of the app = `openapi.yaml` | API inventory | green |
| CON-A2 | contract | response DTO fields = contract schema properties/required | contract | green |
| UNIT-A1 | unit | problem+json shape, generic 500 | errors | green |
| UNIT-A2 | unit | cursor round-trip; tampered cursor rejected | pagination | green |
| SEC-A1 | security | missing/invalid signature → 401 | T1 | green |
| SEC-A2 | security | body changed after signing → 401 | T2 | green |
| SEC-A3 | security | stale or future timestamp → 401 | T3 | green |
| SEC-A4 | security | no/wrong forward token → 401 on every `/v1` route; `/healthz` open | T4 | green |
| SEC-A5 | security | injection strings in `change_id` → 422, never 500 | T5 | green |
| SEC-A6 | security | malformed cursor → 400 | T5 | green |
| SEC-A7 | security | body > limit → 413; > max tests → 422 | T7 | green |
| SEC-A8 | security | unhandled error → generic 500 problem with `trace_id`, no internals | T9, A10 | green |
| SEC-A9 | security | docs disabled by default; security headers present | T9, A02 | green |
| SEC-A10 | security | unknown fields → 422 | T13 | green |
| SEC-A11 | security | settings fail fast: missing secrets, short secrets, non-`_test` DB in test env | T16, A10 | green |
| SEC-A12 | security | diagnostics route 404 unless enabled | A02 | green |
| SEC-A13 | security | Sentry gets no user info, bodies, cookies, query strings, frame locals; request headers allow-listed (no forward token/signature) | T11 | green |
| SEC-D1 | security | `gatekeeper_api` cannot UPDATE/DELETE/TRUNCATE/DDL | T10 | green |
| SEC-D2 | security | `anon`/`authenticated` cannot read tables | T10 | green |

## 11. Workflows (CI/CD)

Jenkins stages (`Jenkinsfile`): `Lint` (ruff, pylint gate), `Types` (mypy), `Test` (all pytest
levels, coverage gate), `Security` (gitleaks, pip-audit), `Upload`. Deploy: Vercel Git integration or
`vercel deploy --prod` after Gerrit submit; migrations with `supabase db push` before deploy.

## 12. Observability

- Logs: JSON lines (`ts`, `level`, `msg`, `trace_id`, plus event fields). Events: `report_ingested`
  (`build_id`, `external_id`, `change_id`, `tests`, `build_created`, `client_ip`), `auth_failed` (`reason`,
  `path`, `client_ip`). Never bodies or secrets.
- Trace id: `X-Request-Id` from the Worker (Cloudflare `cf-ray`) or a new UUID4; echoed in responses and
  problems; set as Sentry tag.
- Sentry (SDK 3): errors, traces (`SENTRY_TRACES_SAMPLE_RATE`), logs (INFO+ forwarded by the SDK's logging
  integration by default); restricted `data_collection` (see §8); alert rule on new
  issues and on 5xx rate (configured in Sentry UI).
- Health: `GET /healthz` (liveness, no DB).

## 13. Changelog

| Date | Change | Why | Ref |
|---|---|---|---|
| 2026-12-03 | Initial version: ingest, changes, trend, flaky, diagnostics | milestone 1–6 | initial commit |
| 2026-12-03 | Sentry SDK 3 options: `send_default_pii`/`enable_logs` no longer exist (start-up would fail with a DSN); replaced by explicit `data_collection`; SEC-A13 added; all tests green | spec/code sync after implementation | uncommitted |
