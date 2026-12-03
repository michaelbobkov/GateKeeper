# Threat model

Date: 2026-12-03. Method: data-flow diagram + STRIDE + OWASP Top 10:2025 + OWASP API Top 10 (2023).

## Data flows and trust boundaries

```mermaid
graph LR
  subgraph TB1[Trust boundary: local CI network]
    Gerrit --> Jenkins --> Uploader
  end
  subgraph TB2[Trust boundary: Cloudflare edge]
    Worker
  end
  subgraph TB3[Trust boundary: Vercel + Supabase]
    API --> DB[(Postgres)]
  end
  Uploader -- "TB1→TB2 internet, HMAC" --> Worker
  Browser -- "internet, untrusted" --> Worker
  Worker -- "TB2→TB3 internet, forward token" --> API
  API --> Sentry
```

## Assets

| Asset | Why it matters |
|---|---|
| Integrity of stored builds/test results | Dashboard and flaky detection are wrong if forged |
| `REPORT_HMAC_SECRET` | Lets anyone write reports |
| `WORKER_FORWARD_TOKEN` | Lets anyone bypass Worker rate limits for reads |
| DB credentials | Full read/write of the data |
| Gerrit Verified vote | Decides whether a change can be submitted |
| Availability of API/DB (free tiers) | DoS can exhaust quotas |

## STRIDE

| ID | Threat | Component | Mitigation | Test |
|---|---|---|---|---|
| T1 | **S**poofed report (no/incorrect signature) | worker, api | HMAC-SHA256, constant-time compare, verified in Worker and API | SEC-W1, SEC-A1 |
| T2 | **T**ampered body after signing | worker, api | signature covers timestamp + raw body | SEC-W2, SEC-A2 |
| T3 | Replay of an old report | worker, api | timestamp in signature, max age 300 s; idempotent on `external_id` | SEC-W3, SEC-A3, INT-A4 |
| T4 | Direct call to API bypassing Worker | api | forward token on every `/v1/*` route, 401 otherwise | SEC-A4 |
| T5 | SQL injection via change_id, test names, cursor | api | parameterised SQL only; strict regex validation of IDs; cursor decoded and type-checked | SEC-A5, SEC-A6 |
| T6 | XML bomb / XXE in CI artefacts | uploader | `defusedxml` | SEC-U1 |
| T7 | Oversized payloads / too many tests (**D**oS) | worker, api | 1 MiB body limit in Worker and API, max 20 000 tests, max 1000-char names | SEC-W4, SEC-A7 |
| T8 | Request flood (**D**oS) | worker | Cloudflare Rate Limiting per IP (ingest 30/min, reads 300/min) | SEC-W5 |
| T9 | **I**nformation disclosure in errors | api | RFC 9457 problem details, generic 500, no stack traces; docs disabled in prod | SEC-A8, SEC-A9 |
| T10 | Over-privileged DB access | database | role `gatekeeper_api`: SELECT/INSERT only, no UPDATE/DELETE/DDL; RLS on; `anon`/`authenticated` revoked | SEC-D1, SEC-D2 |
| T11 | Secret leakage via git, logs, Sentry | all | gitleaks in CI; secrets only in env/secret stores; `SecretStr`; Sentry `data_collection` restricted (no PII, bodies, frame locals; header allow-list); no bodies in logs | SEC-U2, SEC-A13, gitleaks stage |
| T12 | Cross-origin abuse of read API | worker | CORS allow-list = `DASHBOARD_ORIGIN`, GET only, no credentials | SEC-W6 |
| T13 | Mass assignment / unknown fields | api | pydantic models with `extra="forbid"` | SEC-A10 |
| T14 | **E**levation via dependency compromise | all | lock files, frozen installs, pip-audit, pnpm audit, SBOM | security pipeline |
| T15 | Uploader sends secret to wrong host | uploader | URL must be HTTPS (HTTP only for `localhost`) | SEC-U3 |
| T16 | Tests touching non-test DB | tests | settings refuse DB names not ending in `_test` when `APP_ENV=test` | SEC-A11 |
| T17 | **R**epudiation: who sent a report | api | structured log line per ingest with `external_id`, `trace_id`, source IP from `CF-Connecting-IP` | INT-A1 (log asserted) |
| T18 | Script injection / data exfiltration in the dashboard | dashboard | React escaping, no `dangerouslySetInnerHTML`, CSP (`script-src 'self'`, connect-src = Worker origin, `frame-ancestors 'none'`) | SEC-UI1 |

## OWASP Top 10:2025 mapping

| Category | Applies | Measures |
|---|---|---|
| A01 Broken Access Control | yes | deny by default (forward token, HMAC), DB role least privilege + RLS, CORS allow-list |
| A02 Security Misconfiguration | yes | docs/diagnostics off by default, security headers, same config schema in all envs |
| A03 Software Supply Chain Failures | yes | uv.lock / pnpm-lock, frozen installs, pip-audit, pnpm audit, SBOM (CycloneDX), pinned Docker tags |
| A04 Cryptographic Failures | yes | HMAC-SHA256 from stdlib/WebCrypto, TLS everywhere (Vercel, Cloudflare, Supabase `sslmode=require`) |
| A05 Injection | yes | parameterised SQL, validated IDs, React escaping, no `dangerouslySetInnerHTML` |
| A06 Insecure Design | yes | this threat model, limits on payload and pagination |
| A07 Authentication Failures | partial | machine auth only (HMAC + token); no user auth by design |
| A08 Software or Data Integrity Failures | yes | signed reports, no unsafe deserialisation (JSON + pydantic) |
| A09 Security Logging & Alerting Failures | yes | structured ingest/auth-failure logs, Sentry alerts on 5xx |
| A10 Mishandling of Exceptional Conditions | yes | fail closed (missing config → no start; any verification error → 401), global exception handler, DB timeouts |

## OWASP API Top 10 (2023)

API1 BOLA: no per-user objects; all data is shared read-only. API2 Broken Authentication: HMAC +
token. API3 BOPLA: response models list fields explicitly. API4 Unrestricted Resource Consumption:
limits + rate limiting + `limit` max 100/200. API5 BFLA: only one write function, guarded by HMAC.
API6 sensitive business flows: n/a. API7 SSRF: API makes no outbound calls except Sentry; uploader URL
validated. API8 misconfiguration: see A02. API9 inventory: only `/v1`, OpenAPI contract test.
API10 unsafe consumption: dashboard validates API responses with zod.

## Residual risks

- Read endpoints are public unless Cloudflare Access is configured (accepted, ADR 0002).
- Rate limits are per Cloudflare location and approximate.
- A compromised Jenkins can post valid but false reports (same trust as the Verified vote itself).
- Single HMAC secret means a short upload outage during rotation (ADR 0002).
