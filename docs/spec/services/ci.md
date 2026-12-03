# Service: ci (Gerrit + Jenkins)

## 1. Purpose

Local review and CI system started with `infra/docker-compose.yml`:

- **Gerrit** hosts the repository and reviews; a change needs `Verified +1` (Jenkins) and
  `Code-Review +2` (human) to be submitted.
- **Jenkins** runs `Jenkinsfile` on every new patchset (Gerrit Trigger plugin), applies the quality
  gates, uploads the report and votes `Verified`.
- **postgres-test** gives Jenkins a Postgres server for integration tests (no Docker socket).

Quality gates (product requirement):

| Check | Threshold | Where enforced |
|---|---|---|
| Pylint score | ≥ 9.0 | `[tool.pylint.main] fail-under` in `pyproject.toml` |
| Line coverage | ≥ 80 % | `[tool.coverage.report] fail_under` in `pyproject.toml` |
| Failing tests | 0 | pytest exit code |
| Ruff, mypy, ESLint, tsc, secrets, SCA | 0 findings | their exit codes |
| Human review | Code-Review +2 | Gerrit submit rule |

It does not deploy to production automatically (deploy is a manual step after submit).

## 2. Connections

| Direction | Service | Protocol | Purpose | Sync | Auth |
|---|---|---|---|---|---|
| Gerrit → Jenkins | stream-events | SSH 29418 | trigger | async | Jenkins SSH key, `Stream Events` capability |
| Jenkins → Gerrit | `gerrit review` | SSH | vote | sync | same key, `Verified` label permission |
| Jenkins → uploader → worker | HTTPS | report | sync | HMAC credential `gatekeeper-hmac-secret` |
| Jenkins → postgres-test | Postgres | integration tests | sync | local password (test only) |

## 3. Technologies

| Name | Version | Checked |
|---|---|---|
| gerritcodereview/gerrit | 3.14.6-ubuntu24 | Docker Hub tags 2026-12-03 |
| jenkins/jenkins | 2.580.3-lts-jdk21 | same |
| postgres | 17.12-alpine | same |
| uv (in Jenkins image) | 0.13.12 | `ghcr.io/astral-sh/uv:0.13.12` |
| Node.js (in Jenkins image) | 26.14.0 (SHA-256 verified tarball) | nodejs.org 2026-12-03 |
| gitleaks (in Jenkins image) | 8.30.1 (checksum verified) | GitHub releases |
| Jenkins plugins | `infra/jenkins/plugins.txt` (latest at image build) | – |

## 4. Structure

```text
infra/
  docker-compose.yml        # gerrit, jenkins, postgres-test
  jenkins/Dockerfile        # Jenkins + uv + Node + pnpm + gitleaks
  jenkins/plugins.txt
Jenkinsfile                 # per-change pipeline
ci/Jenkinsfile.security     # nightly security pipeline
```

## 5. API

Not applicable. Pipeline stages:

`Setup → Lint → Types → Test → Worker → Dashboard → Security → (post) Upload report`.
Every stage is wrapped in `catchError(buildResult: 'FAILURE', stageResult: 'FAILURE')` so all stages
run and the report is always uploaded; the build result decides the vote.

## 6. Data model

Jenkins artefacts: `pylint.json`, `pytest.xml`, `coverage.xml`, `report.json`, SBOMs (nightly).

## 7. Configuration

Jenkins credentials (never in git): `gatekeeper-hmac-secret` (secret text), `gatekeeper-url`
(secret text or global env), Gerrit SSH key. Compose variables in `infra/.env` (from
`infra/.env.example`): `POSTGRES_TEST_PASSWORD`, ports.

## 8. Security

Containers bound to `127.0.0.1` only; Jenkins runs as the `jenkins` user (not root); no Docker socket
mounted; downloads in the Dockerfile are checksum-verified; credentials via Jenkins credentials
binding; `gitleaks` runs on every build.

## 9. Performance

Pipeline target < 5 min. `uv sync --frozen` and `pnpm install --frozen-lockfile` use caches in the
Jenkins home volume.

## 10. Tests

| ID | Level | Checks | Status |
|---|---|---|---|
| CON-C1 | contract | gate thresholds in `pyproject.toml` = this spec (9.0, 80) and `Jenkinsfile` uses them (no hard-coded duplicates) | green |
| E2E-C1 | manual e2e | a change with a failing test gets `Verified -1` and cannot be submitted (README walkthrough) | green |
| E2E-C2 | manual e2e | a good change gets `Verified +1` and appears on the dashboard | green |

## 11. Workflows

This service *is* the workflow. Nightly: `ci/Jenkinsfile.security` (Trivy config scan of `infra/` pinned by digest, pip-audit, pnpm audit, gitleaks
full history, CycloneDX SBOMs, optional OWASP ZAP baseline against `STAGING_URL`).

## 12. Observability

Jenkins console logs and archived artefacts; Gerrit shows the vote and a link to the build.

## 13. Changelog

| Date | Change | Why | Ref |
|---|---|---|---|
| 2026-12-03 | Initial version | milestone 2 | initial commit |
| 2026-12-03 | Nightly Trivy IaC/container-config stage (0.77.0, digest-pinned); audit script run via `sh` (no git exec bit needed); prettier/eslint configs for both TS packages | security gates (Phase 6) | uncommitted |
