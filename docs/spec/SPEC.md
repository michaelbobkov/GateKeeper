# GateKeeper: global specification

Status: v0.1.0 (initial build). Owner: project maintainer. Last sync with code: 2026-12-03.

## 1. Purpose and boundaries

GateKeeper collects Pylint and Pytest results from the Jenkins pipeline that verifies every Gerrit
change, stores them in Postgres (Supabase), and shows per-change quality trends and flaky tests on a
dashboard.

**In scope**

- Quality gates in CI: Pylint score >= 9.0, line coverage >= 80 %, 0 failing tests. Jenkins votes
  `Verified +1/-1` on the Gerrit change; a human gives `Code-Review +2`.
- Parsing CI artefacts (Pylint `json2`, JUnit XML, Cobertura XML) into one signed JSON report.
- Ingesting reports through a Cloudflare Worker (signature check, rate limit) into a FastAPI API.
- Read API and dashboard: change list, per-change trend, flaky tests.
- Flaky test rule: the same `test_name` has at least one pass **and** at least one fail/error for
  the same `commit_sha`.
- Monitoring of the API with Sentry (errors, traces, logs).

**Out of scope**

- User accounts, login, roles. The dashboard is read-only; access control to it is configuration
  (Cloudflare Access), not code. See ADR 0002.
- Editing or deleting data through the API (append-only; retention is a DB job, see api spec §6).
- Running tests or lint itself (Jenkins does that).
- Gerrit/Jenkins high availability; they run locally in Docker Compose for the demo.

## 2. Services

Modular monolith on the Python side: one package, two entry points. Separate deployables only where
the platform forces it (Worker on Cloudflare, static dashboard). See ADR 0001.

| Name | Purpose | Language / framework | Type | Spec |
|---|---|---|---|---|
| uploader | Parse CI artefacts, build and sign the report, send it | Python 3.14, stdlib + pydantic + defusedxml | CLI (runs in Jenkins) | [services/uploader.md](services/uploader.md) |
| api | Validate and store reports, serve read endpoints | Python 3.14, FastAPI, psycopg 3 | API (Vercel Function) | [services/api.md](services/api.md) |
| database | Schema, RLS, least-privilege role | PostgreSQL 17 (Supabase) | DB | part of [services/api.md](services/api.md) §6 |
| worker | Single public entry point: HMAC check, rate limit, CORS, forward to API | TypeScript, Cloudflare Workers | gateway | [services/worker.md](services/worker.md) |
| dashboard | Read-only UI | TypeScript, React 19, Gravity UI | frontend (Vercel static) | [services/dashboard.md](services/dashboard.md) |
| ci | Gerrit review, Jenkins pipeline, quality gates | Gerrit 3.14, Jenkins LTS, Groovy | infra (Docker Compose) | [services/ci.md](services/ci.md) |

## 3. Technology stack

Versions are the latest stable releases, checked on 2026-12-03 against the registries
(`pypi.org/pypi/<pkg>/json`, `pnpm view <pkg> version`, Docker Hub tags API, `nodejs.org/dist/index.json`).
Exact resolved versions live in `uv.lock` and `pnpm-lock.yaml`.

| Area | Choice | Version | Note |
|---|---|---|---|
| Python runtime | CPython | 3.14 (`.python-version`) | Vercel supports 3.12–3.14 |
| Python package manager | uv | 0.13.12 | `uv sync --frozen` in CI |
| API framework | FastAPI | 0.165.0 | |
| Validation / config | pydantic, pydantic-settings | 2.14.4, 2.16.4 | |
| DB driver | psycopg (binary) | 3.3.9 | raw parameterised SQL, no ORM (ADR 0003) |
| XML parsing | defusedxml | 0.7.1 | XXE / entity-expansion safe |
| Monitoring | sentry-sdk | 3.0.2 | errors + traces + logs; restricted `data_collection` |
| Python lint / format | Ruff | 0.17.6 | incl. `S` (bandit) rules |
| Quality gate lint | Pylint | 4.1.5 | `--fail-under=9.0` (product requirement) |
| Types | mypy (strict) | 2.4.1 | |
| Tests | pytest, pytest-cov, testcontainers, httpx2 | 9.2.0, 7.1.0, 4.15.0, see lock | httpx2: Starlette `TestClient` transport (httpx deprecated there) |
| SCA (Python) | pip-audit | 2.10.1 | |
| JS runtime | Node.js LTS | 26.14.0 (`.nvmrc`); >= 24 accepted | |
| JS package manager | pnpm | 12.15.0 | workspace: `worker`, `dashboard` |
| Language | TypeScript | 6.0.3 | 7.x not yet supported by typescript-eslint (`<6.1.0`) |
| UI kit | @gravity-ui/uikit, @gravity-ui/charts, @gravity-ui/icons | 8.3.0, 2.1.0, 2.24.1 | user requirement: Gravity UI |
| UI framework / build | React, Vite, @vitejs/plugin-react | 19.3.1, 8.4.1, 6.3.1 | |
| Runtime validation (TS) | zod | 4.6.7 | API responses, config |
| JS tests | Vitest, Testing Library, jsdom | 5.1.2, 16.3.3, 31.0.1 | |
| JS lint / format | ESLint, typescript-eslint, Prettier | 10.16.0, 8.74.0, 3.10.1 | Prettier 3.10.2 is younger than pnpm's `minimumReleaseAge` |
| Edge | Cloudflare Workers, Wrangler | 4.170.0 | Rate Limiting binding (GA) |
| DB | Supabase Postgres | 17.x (`supabase/postgres:17.12.0.006`) | tests: `postgres:17.12-alpine` |
| Review | Gerrit | `gerritcodereview/gerrit:3.14.6-ubuntu24` | |
| CI | Jenkins LTS | `jenkins/jenkins:2.580.3-lts-jdk21` | Gerrit Trigger plugin |
| Secret scan | gitleaks | 8.30.1 | |
| IaC / container config scan | Trivy | 0.77.0 (digest-pinned) | nightly |

## 4. Service graph

See [graph.md](graph.md). Summary: Jenkins → Worker → API → Postgres; Dashboard → Worker → API;
API → Sentry. No cycles, longest synchronous chain is 2 hops (browser → Worker → API).

## 5. Cross-cutting requirements

| Topic | Rule |
|---|---|
| Authentication (ingest) | HMAC-SHA256 over `"{timestamp}.{body}"`, header `X-Gatekeeper-Signature: sha256=<hex>`, `X-Gatekeeper-Timestamp: <unix s>`, max age 300 s. Checked by the Worker **and** the API (defence in depth). ADR 0002. |
| Authentication (Worker → API) | Shared secret header `X-Gatekeeper-Forward-Token`, constant-time compare; API rejects every `/v1/*` request without it. |
| Authorisation | No user roles. Ingest = holder of HMAC secret (Jenkins only). Reads = anyone who can reach the Worker (restrict with Cloudflare Access if needed). DB: API uses role `gatekeeper_api` (SELECT/INSERT only), RLS on all tables. |
| API style | REST/JSON, OpenAPI 3.1 contract `api/openapi.yaml` (source of truth), path versioning `/v1`, snake_case, ISO 8601 UTC, string IDs, cursor pagination, RFC 9457 errors. |
| Errors | `application/problem+json` with `type`, `title`, `status`, `detail`, `trace_id`; no stack traces or internals; unknown errors → 500 + Sentry event. Fail closed. |
| Logging | JSON lines to stdout, no secrets, no request bodies; `trace_id` on every line. |
| Observability | Sentry (errors, traces at `SENTRY_TRACES_SAMPLE_RATE`, logs; no PII, bodies or frame locals). Cloudflare Workers Logs on the Worker. `GET /healthz`. |
| Rate limiting | Cloudflare Rate Limiting binding in the Worker: ingest 30/min per IP, reads 300/min per IP. |
| Config | `.env` → one typed settings module per component (`gatekeeper/config.py`, `api/config.py`, `worker/src/config.ts`, `dashboard/src/config.ts`). Fail fast on missing/invalid values. |
| Versioning | `/v1`; breaking changes → `/v2`, old version announced with `Deprecation`/`Sunset` headers for >= 90 days. |

## 6. Threat model

Summary: assets are the integrity of quality data and the Verified vote, the HMAC/forward secrets and
DB credentials. Main threats: forged or replayed reports, direct calls to the API bypassing the
Worker, SQL injection, XML bombs in CI artefacts, abuse/DoS, secret leaks. Details and the OWASP
Top 10:2025 mapping: [threat-model.md](threat-model.md).

## 7. Environments

| Env | Where | Env files | DB |
|---|---|---|---|
| local | developer machine, `infra/docker-compose.yml` (Gerrit, Jenkins, Postgres); `pnpm bootstrap` / `pnpm dev` (`scripts/dev.mjs`, same in PowerShell and bash) | `.env`, `infra/.env`, `worker/.dev.vars`, `dashboard/.env.local` (generated from `*.example` with matching random secrets) | local Postgres `gatekeeper` |
| test | pytest / vitest, Jenkins | `.env.test` (from `.env.test.example`) | throw-away DB whose name ends in `_test` (testcontainers or `TEST_DATABASE_ADMIN_URL`) |
| staging | Vercel preview + Worker `--env staging` + Supabase branch | Vercel/Cloudflare settings | Supabase branch |
| prod | Vercel production + Worker + Supabase project | Vercel/Cloudflare settings, Jenkins credentials | Supabase |

Real `.env*` files are git-ignored; only `*.example` files are committed.

## 8. Non-functional requirements

| Metric | Target |
|---|---|
| Ingest p95 (Worker → API → DB), 2 000 tests per report | < 800 ms |
| Read endpoints p95 | < 300 ms at 100 k builds / 10 M test results |
| Throughput | 1 report/s sustained, 300 reads/min per client |
| Report size | <= 1 MiB, <= 20 000 tests |
| Availability (API) | 99.5 % monthly (Vercel + Supabase SLAs) |
| Dashboard Core Web Vitals | LCP <= 2.5 s, INP <= 200 ms, CLS <= 0.1; initial JS <= 350 kB gzip |

## 9. Decisions

- [0001 Modular monolith and minimal services](decisions/0001-modular-monolith.md)
- [0002 Report signing and Worker-only API access](decisions/0002-report-signing.md)
- [0003 Raw SQL with psycopg, Supabase SQL migrations](decisions/0003-data-access-and-migrations.md)
- [0004 CI is Jenkins, not GitHub Actions; uv dependency groups](decisions/0004-ci-jenkins.md)
- [0005 Flaky-test detection in SQL](decisions/0005-flaky-detection-in-sql.md)

## 10. Assumptions

- Gerrit Change-Id format `I` + 40 hex chars; commit SHA-1 40 hex chars.
- Builds of the same patchset (re-triggers) produce the same `commit_sha`; that is how flaky tests appear.
- Quality data is internal but not secret; read endpoints are not authenticated in code (ADR 0002, "Reads").
- Single Jenkins controller; reports come only from it.
