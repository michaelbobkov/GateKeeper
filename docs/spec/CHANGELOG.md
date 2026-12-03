# Specification changelog

| Date | Change | Why |
|---|---|---|
| 2026-12-03 | Initial specification: SPEC, graph, threat model, ADR 0001–0005, specs for uploader, api, worker, dashboard, ci; OpenAPI contract v1 | project start |
| 2026-12-03 | Implementation sync: all test statuses green; SEC-A13 (Sentry data collection), SEC-UI1 + T18 (dashboard CSP); Sentry SDK 3 options; legacy Gravity Table decision; Trivy nightly stage; versions corrected (Prettier 3.10.1, zod 4.6.7, httpx2) | code written; Phase 5–7 findings |
| 2026-12-03 | Cross-shell developer commands: `pnpm bootstrap`, `dev`, `demo`, `check`, `security`, `db:*`, `uv` (Node scripts `scripts/dev.mjs`, `scripts/uv.mjs`; uv found even when not on PATH) | local commands failed in PowerShell (`uv` not on PATH, bash-only syntax) |
