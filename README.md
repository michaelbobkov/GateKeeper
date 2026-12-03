# GateKeeper

Code-quality dashboard for a Gerrit + Jenkins workflow. Every patchset is checked by Jenkins (Pylint,
Pytest, coverage). The result is the Gerrit **Verified** vote, and a signed report is stored so the
dashboard shows the quality trend per change and flags **flaky tests** (same test passed and failed on
the same commit).

```mermaid
graph LR
  Dev[git push] --> Gerrit
  Gerrit -->|patchset-created| Jenkins
  Jenkins -->|Verified ±1| Gerrit
  Jenkins -->|signed JSON report| Worker[Cloudflare Worker<br/>HMAC check, rate limit]
  Worker -->|forward token| API[FastAPI on Vercel]
  API --> DB[(Supabase Postgres)]
  API --> Sentry
  Dashboard[Dashboard on Vercel<br/>Gravity UI] -->|GET /v1/*| Worker
```

| Gate (blocks submit) | Threshold | Where it is set |
|---|---|---|
| Pylint score | ≥ 9.0 | `pyproject.toml` `[tool.pylint.main] fail-under` |
| Coverage | ≥ 80 % | `pyproject.toml` `[tool.coverage.report] fail_under` |
| Failing tests | 0 | pytest exit code |
| Code-Review | +2 | Gerrit submit requirement |

Specification (source of truth): [docs/spec/SPEC.md](docs/spec/SPEC.md), with
[service graph](docs/spec/graph.md), [threat model](docs/spec/threat-model.md),
[ADRs](docs/spec/decisions/) and per-service specs in [docs/spec/services/](docs/spec/services/).
API contract: [api/openapi.yaml](api/openapi.yaml).

## Repository layout

```text
api/                 FastAPI app (ingest + read API), openapi.yaml
gatekeeper/          shared Python package: models, signing, artefact parsers, uploader CLI
tests/               unit, integration (real Postgres), contract, security tests
worker/              Cloudflare Worker (signature check, rate limit, forwarding, CORS)
dashboard/           React + Gravity UI single-page app
supabase/migrations/ SQL migrations (tables, RLS, least-privilege role)
infra/               docker-compose: Gerrit, Jenkins, Postgres (local only)
ci/                  nightly security pipeline
Jenkinsfile          per-patchset pipeline (the Verified vote)
```

## Prerequisites

| Tool | Version | Install |
|---|---|---|
| Python | 3.14 | `uv python install 3.14` |
| uv | 0.13.12 | <https://docs.astral.sh/uv/> |
| Node.js | 26 LTS (≥ 24 works) | <https://nodejs.org/> |
| pnpm | 12.15.0 | `corepack enable` (version comes from `package.json`) |
| Docker | any recent | for Postgres, Gerrit, Jenkins and the integration tests |

## 1. Local quick start (no Gerrit/Jenkins)

```sh
uv sync --frozen
pnpm install --frozen-lockfile
```

Create the git-ignored config files from the examples and put **random** secrets in them
(`python -c "import secrets; print(secrets.token_urlsafe(48))"`). `REPORT_HMAC_SECRET` and
`WORKER_FORWARD_TOKEN` must be identical in `.env` and `worker/.dev.vars`; `GATEKEEPER_APP_PASSWORD`
in `infra/.env` must match the password in `DATABASE_URL` of `.env`.

```sh
cp .env.example .env
cp infra/.env.example infra/.env
cp worker/.dev.vars.example worker/.dev.vars
cp dashboard/.env.example dashboard/.env.local
```

Start the database. On first start it applies `supabase/migrations/` and creates the login role
`gatekeeper_app` (granted `gatekeeper_api`: SELECT/INSERT only, RLS enforced):

```sh
docker compose -f infra/docker-compose.yml up -d postgres-dev
```

Run the three components, each in its own terminal:

```sh
uv run uvicorn api.main:app --port 8000                 # API      http://localhost:8000/healthz
pnpm --filter @gatekeeper/worker dev                    # Worker   http://localhost:8787
pnpm --filter @gatekeeper/dashboard dev                 # Dashboard http://localhost:5173
```

Send a report built from the sample artefacts (the uploader reads `GATEKEEPER_URL` and
`REPORT_HMAC_SECRET` from `.env`):

```sh
uv run gatekeeper upload --external-id demo-1 \
  --change-id I0123456789abcdef0123456789abcdef01234567 --patchset 1 \
  --commit-sha 0123456789abcdef0123456789abcdef01234567 \
  --status passed --duration-s 42 \
  --pylint tests/fixtures/pylint.json --junit tests/fixtures/pytest.xml --coverage tests/fixtures/coverage.xml
```

The change appears on the dashboard. A test is listed under **Flaky tests** when two builds of the same
`--commit-sha` (e.g. a re-triggered Jenkins build) report it once as passed and once as failed.

## 2. Tests and quality gates (same commands as Jenkins)

```sh
uv run ruff check . && uv run ruff format --check .
uv run pylint gatekeeper api                     # fails under 9.0
uv run mypy                                      # strict
uv run pytest --cov                              # fails under 80 % coverage
pnpm -r run lint && pnpm -r run typecheck && pnpm -r run test
pnpm format:check
VITE_API_BASE_URL=https://example.test pnpm --filter @gatekeeper/dashboard build
pnpm --filter @gatekeeper/dashboard size          # initial JS ≤ 350 kB gzip
sh scripts/audit-python.sh && pnpm audit --prod --audit-level high
```

Integration tests need a throw-away Postgres. By default they start `postgres:17.12-alpine` with
testcontainers (Docker must run). To use the compose database instead, copy `.env.test.example` to
`.env.test`, start `postgres-test` and set `TEST_DATABASE_ADMIN_URL`. Each run creates and drops its own
database whose name ends in `_test`; the settings refuse any other database name in `APP_ENV=test`.

## 3. Gerrit + Jenkins (local)

```sh
docker compose -f infra/docker-compose.yml up -d     # gerrit :8080, jenkins :8081, postgres-test, postgres-dev
```

**Gerrit** (<http://localhost:8080>, the first account becomes admin):

1. Create the project (e.g. `gatekeeper`) and push this repository to it.
2. Add the `Verified` label in the project's `project.config` (`refs/meta/config`):

   ```ini
   [label "Verified"]
       function = NoBlock
       value = -1 Fails
       value = 0 No score
       value = +1 Verified
       defaultValue = 0
   [submit-requirement "Verified"]
       submittableIf = label:Verified=MAX AND -label:Verified=MIN
       applicableIf = is:true
   ```

   `Code-Review` (+2 to submit) is defined in `All-Projects` by default.
3. Create a service user `jenkins` in the *Service Users* group with an SSH key, and allow it
   `label-Verified -1..+1` and `Read` on `refs/*`, plus *Stream Events*.

**Jenkins** (<http://localhost:8081>, initial password: `docker compose -f infra/docker-compose.yml exec jenkins cat /var/jenkins_home/secrets/initialAdminPassword`):

1. *Gerrit Trigger* → add server `gerrit`: host `gerrit`, SSH port 29418, user `jenkins` and its key,
   front-end URL `http://localhost:8080/`. Votes: *Successful* Verified +1, *Failed* Verified -1.
2. Add the credentials (kind *Secret text*); the pipeline uses them by ID:

   | ID | Value |
   |---|---|
   | `gatekeeper-hmac-secret` | same `REPORT_HMAC_SECRET` as the Worker |
   | `gatekeeper-url` | Worker URL, **https** (e.g. the staging `*.workers.dev` URL) |
   | `gatekeeper-test-db-admin-url` | `postgresql://postgres:<POSTGRES_TEST_PASSWORD>@postgres-test:5432/postgres` |

   The uploader only allows plain HTTP to `localhost`, so a Jenkins container cannot upload to a Worker
   running on your host; use a deployed Worker, or upload by hand as in §1.
3. New *Pipeline* job → *Pipeline script from SCM* → Gerrit repository, branch `$GERRIT_REFSPEC`,
   refspec `refs/changes/*:refs/changes/*`, script path `Jenkinsfile`. Trigger: *Gerrit event* →
   *Patchset Created*, project `gatekeeper`, branch `**`.

Now `git push origin HEAD:refs/for/main`: a change that breaks a gate gets **Verified -1** and cannot
be submitted; a good change gets **Verified +1** and its report appears on the dashboard. A failed
upload never changes the vote.

The nightly security pipeline is `ci/Jenkinsfile.security` (SCA, full-history gitleaks, Trivy config
scan, SBOMs, optional ZAP baseline against `STAGING_URL`).

## 4. Deploy

Order: database → API → Worker → dashboard. Secrets live only in the platform secret stores
(Vercel env, `wrangler secret`, Jenkins credentials); never in git.

### Supabase

```sh
supabase link --project-ref <ref>
supabase db push                                   # applies supabase/migrations/
```

Then, in the SQL editor, create the API login role (keep the password in a secret store):

```sql
create role gatekeeper_app login password '<random password>';
grant gatekeeper_api to gatekeeper_app;
```

`DATABASE_URL` uses the **transaction pooler** (port 6543) with TLS:
`postgresql://gatekeeper_app.<ref>:<password>@<pooler-host>:6543/postgres?sslmode=require`.
The API never uses the `service_role` key; RLS is enabled and forced on all tables.

### API (Vercel, Python)

Create a Vercel project at the repository root (entrypoint `api.main:app` from `pyproject.toml`) and set:
`APP_ENV=prod`, `DATABASE_URL`, `REPORT_HMAC_SECRET`, `WORKER_FORWARD_TOKEN`, `SENTRY_DSN`
(see `.env.example` for the optional settings). `APP_ENV=prod` refuses to start with API docs or
diagnostics enabled.

### Worker (Cloudflare)

Set the real `API_ORIGIN` and `DASHBOARD_ORIGIN` in `worker/wrangler.jsonc` (the placeholder
`*.invalid` origins make the Worker fail closed), then:

```sh
cd worker
pnpm exec wrangler secret put REPORT_HMAC_SECRET
pnpm exec wrangler secret put WORKER_FORWARD_TOKEN
pnpm run deploy                                    # staging: pnpm exec wrangler deploy --env staging
```

### Dashboard (Vercel, static)

Second Vercel project with root directory `dashboard/` (settings come from `dashboard/vercel.json`) and
`VITE_API_BASE_URL=<Worker URL>`. The build fails without it; it also becomes the CSP `connect-src`.

### Secret rotation

`REPORT_HMAC_SECRET`: Jenkins credential + Worker secret + API env. `WORKER_FORWARD_TOKEN`: Worker
secret + API env. Change both sides in one maintenance window (ADR 0002); reports signed with the old
secret are rejected with 401 and the Verified vote is unaffected.

## 5. Check that errors reach Sentry

Run on **staging** (`APP_ENV=staging`; prod forbids the diagnostics route):

1. Set `SENTRY_DSN` and `DIAGNOSTICS_ENABLED=true` on the staging API and redeploy.
2. Call the route directly on the API (the Worker does not expose it):

   ```sh
   curl -i -X POST "https://<staging-api>/v1/diagnostics/sentry-error" \
     -H "X-Gatekeeper-Forward-Token: $WORKER_FORWARD_TOKEN"
   ```

   You get a generic `500` problem with a `trace_id`.
3. In Sentry, the issue *RuntimeError: GateKeeper diagnostics: intentional test error for Sentry* appears, tagged with
   the same `trace_id`. Sentry receives no request bodies, cookies, user data or frame variables.
4. Set `DIAGNOSTICS_ENABLED=false` again.

## Security

HMAC-signed reports (checked by the Worker and again by the API), Worker-only API access via a forward
token, rate limiting at the edge, strict input models, parameterised SQL, least-privilege DB role with
RLS, generic error responses, CSP on the dashboard. Details: [threat model](docs/spec/threat-model.md).
Report vulnerabilities privately to the maintainers, not in public issues.
