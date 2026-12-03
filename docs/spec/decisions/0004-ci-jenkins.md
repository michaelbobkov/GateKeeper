# ADR 0004: CI is Jenkins, not GitHub Actions; uv dependency groups

Date: 2026-12-03. Status: accepted.

## Context

The project plan uses Gerrit + Jenkins. The engineering standard suggests `.github/workflows/*`.

## Decision

- All pipelines are Jenkins declarative pipelines: `Jenkinsfile` (per change: lint, types, tests,
  security scans, gates, upload, vote) and `ci/Jenkinsfile.security` (nightly: SCA, secrets, SBOM,
  optional ZAP baseline against staging). One CI system, no GitHub Actions.
- Python tooling via uv: dev tools live in the PEP 735 dependency group `dev` (not a `dev` extra as
  the plan text says), installed with `uv sync --frozen`.
- Gates run as separate stages wrapped in `catchError` so every stage runs and all data is uploaded,
  but the build result is FAILURE when any gate fails → Gerrit Trigger votes Verified -1.
- Pylint uses `--output-format=json2` (the `json` format has no score).
- Integration tests in Jenkins use the `postgres-test` service from Docker Compose through
  `TEST_DATABASE_ADMIN_URL`, so Jenkins needs no Docker socket.

## Consequences

Branch protection is Gerrit's: `Verified +1` and `Code-Review +2` are required to submit
(Gerrit `Verified` label configured in `All-Projects`, see ci spec).
