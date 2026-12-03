# Service: worker

## 1. Purpose

Cloudflare Worker, the single public entry point of GateKeeper.

- `POST /v1/reports`: rate limit (per IP), body size check, HMAC + timestamp check, then forward the
  unchanged body and signature headers to the API with the forward token.
- `GET /v1/changes`, `GET /v1/changes/{id}/builds`, `GET /v1/flaky-tests`: rate limit, CORS for the
  dashboard origin, forward with the forward token.
- `OPTIONS` preflight for the read routes from `DASHBOARD_ORIGIN`.
- Everything else: 404 (unknown path) or 405 (known path, wrong method).

It does **not** store data, transform payloads, or cache responses.

## 2. Connections

| Direction | Service | Protocol | Purpose | Sync | Auth |
|---|---|---|---|---|---|
| inbound | uploader | HTTPS POST | reports | sync | HMAC |
| inbound | dashboard (browser) | HTTPS GET + CORS | reads | sync | none / Cloudflare Access |
| outbound | api | HTTPS | forward | sync, 15 s timeout | forward token |

```mermaid
graph LR
  Uploader -->|HMAC| Worker[worker]
  Browser -->|GET| Worker
  Worker -->|forward token| API
```

## 3. Technologies and libraries

| Name | Version | Why | Checked |
|---|---|---|---|
| Cloudflare Workers runtime + Web Crypto | compat date 2026-12-01 | HMAC verify (`crypto.subtle.verify`, constant time) | – |
| Rate Limiting binding | GA | per-IP limits, no own counters | docs 2026-12-03 |
| wrangler | 4.170.0 | dev/deploy, `wrangler types` | `pnpm view`, lock |
| zod | lock | env validation | lock |
| vitest | 5.1.2 | unit tests in Node (Web Crypto/Fetch available in Node 24+) | lock |

`@cloudflare/vitest-pool-workers` not used: it pins vitest 4; the handler is a pure function of
`(Request, Env)`, so Node tests with a stub rate limiter cover it.

## 4. Project structure

```text
worker/
  src/index.ts      # fetch handler: routing, CORS, rate limit, forwarding
  src/config.ts     # parse Env with zod (only env reader); fail closed → 500
  src/signature.ts  # HMAC verification (mirror of gatekeeper/signing.py)
  src/problem.ts    # RFC 9457 responses
  test/*.test.ts    # unit + security tests
  wrangler.jsonc    # bindings, vars; secrets via `wrangler secret put`
```

## 5. API

Same paths as the API contract (`api/openapi.yaml`) except `/healthz` and `/v1/diagnostics/*`
(not routed). Additional Worker responses: 404, 405, 413, 429 (`Retry-After: 60`), 502 (API
unreachable), 500 (config invalid). All errors are problem+json.

## 6. Data model

None. Stateless.

## 7. Configuration

| Name | Kind | Required | Example |
|---|---|---|---|
| `API_ORIGIN` | var, https URL | yes | `https://gatekeeper-api.vercel.app` |
| `DASHBOARD_ORIGIN` | var, origin | yes | `https://gatekeeper-dashboard.vercel.app` |
| `SIGNATURE_MAX_AGE_S` | var, int | no (300) | `300` |
| `MAX_BODY_BYTES` | var, int | no (1048576) | `1048576` |
| `REPORT_HMAC_SECRET` | secret ≥ 32 chars | yes | `wrangler secret put` |
| `WORKER_FORWARD_TOKEN` | secret ≥ 32 chars | yes | `wrangler secret put` |
| `INGEST_LIMITER` | ratelimit binding | yes | 30 / 60 s |
| `READ_LIMITER` | ratelimit binding | yes | 300 / 60 s |

Local: `worker/.dev.vars` (git-ignored, from `.dev.vars.example`).

## 8. Security

T1–T4, T7, T8, T12 of the threat model. The client cannot inject `X-Gatekeeper-Forward-Token`
(request headers are rebuilt from an allow-list). Only `Content-Type`, signature headers and
`X-Request-Id` (= `cf-ray`) are forwarded. Rate-limit key = `CF-Connecting-IP`.

## 9. Performance

Body read once (bounded), HMAC on ≤ 1 MiB < 5 ms. No caching of reads (data changes per build).

## 10. Tests

| ID | Level | Checks | Requirement | Status |
|---|---|---|---|---|
| UNIT-W1 | unit | valid ingest forwarded to `API_ORIGIN` with token, same body and signature headers | forward | green |
| UNIT-W2 | unit | reads forwarded with query; unknown path 404; wrong method 405 | routing | green |
| UNIT-W3 | unit | invalid/missing env → 500 problem, nothing forwarded | fail closed | green |
| UNIT-W4 | unit | upstream error → 502 problem | resilience | green |
| SEC-W1 | security | missing/invalid signature → 401, not forwarded | T1 | green |
| SEC-W2 | security | tampered body → 401 | T2 | green |
| SEC-W3 | security | stale timestamp → 401 | T3 | green |
| SEC-W4 | security | Content-Length or actual body > limit → 413 | T7 | green |
| SEC-W5 | security | limiter says no → 429 with Retry-After | T8 | green |
| SEC-W6 | security | CORS only for `DASHBOARD_ORIGIN`, GET only; other origins get no ACAO | T12 | green |
| SEC-W7 | security | client-supplied forward token is not passed through | T4 | green |

## 11. Workflows

Jenkins stage `Worker` (pnpm: lint, typecheck, test). Deploy: `pnpm --filter worker run deploy`
(`wrangler deploy`), staging with `--env staging`.

## 12. Observability

Workers Logs enabled (`observability.enabled`). Logs one JSON line per rejected request (reason,
path, ip) and per forward (status, ms). No bodies, no secrets.

## 13. Changelog

| Date | Change | Why | Ref |
|---|---|---|---|
| 2026-12-03 | Initial version | milestone 4 | initial commit |
| 2026-12-03 | Tests green (42, 99 % lines); added dot-segment normalisation and runtime entry-point tests; zod 4 `z.url()`; dev-only `ws` override (GHSA-37g9-w4hg-h9qr via wrangler → miniflare) | spec/code sync after implementation | uncommitted |
