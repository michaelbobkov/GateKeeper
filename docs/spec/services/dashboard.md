# Service: dashboard

## 1. Purpose

Read-only single-page app built with **Gravity UI** (user requirement), hosted as static files on
Vercel. Views:

1. **Changes** – table of Gerrit changes with the latest build: status label, Pylint score, coverage,
   test counts, build count, last build time; "Load more" (cursor pagination).
2. **Change detail** – line chart (Gravity UI Charts) of Pylint score and coverage over builds, with
   the 9.0 / 80 % gate lines, plus a table of the builds.
3. **Flaky tests** – table of tests that passed and failed on the same commit.

State in the URL (`?view=flaky`, `?change=I…`) so links can be shared. Light/dark theme follows the OS.

It does **not** write data, authenticate users, or call anything except the Worker.

## 2. Connections

| Direction | Service | Protocol | Purpose | Sync | Auth |
|---|---|---|---|---|---|
| outbound | worker | HTTPS GET (CORS) | read API | sync, 10 s timeout | none (Cloudflare Access optional) |

```mermaid
graph LR
  Browser[dashboard] -->|GET /v1/*| Worker
```

## 3. Technologies and libraries

| Name | Version | Why | Checked |
|---|---|---|---|
| @gravity-ui/uikit | 8.3.0 | components, theme (required) | 2026-12-03 `pnpm view`; lock |
| @gravity-ui/charts | 2.1.0 | trend line chart (Gravity UI family) | same |
| @gravity-ui/icons | 2.24.1 | icons used by uikit/charts | same |
| react / react-dom | 19.3.1 | UI runtime (uikit peer) | same |
| zod | 4.6.7 | validate API responses and config | same |
| @hello-pangea/dnd, react-window ^1, react-virtualized-auto-sizer ^1 | 18.0.1, 1.8.11, 1.0.26 | optional peers that the `@gravity-ui/uikit/legacy` barrel imports (needed at build time) | same |
| vite / @vitejs/plugin-react | 8.4.1 / 6.3.1 | build | same |
| vitest, @testing-library/react, jsdom | 5.1.2, 16.3.3, 31.0.1 | tests | same |

No router (two views + query string via `URLSearchParams`), no data-fetching library (three GETs).

Tables use `Table` from `@gravity-ui/uikit/legacy` (uikit 8 moved it there). The successor
`@gravity-ui/table` was rejected: it requires lodash and dnd-kit as peers for sorting/virtualisation
features the dashboard does not use. The ESLint `no-deprecated` rule allow-lists exactly this import.

## 4. Project structure

```text
dashboard/
  index.html
  src/main.tsx            # bootstrap, ThemeProvider
  src/config.ts           # import.meta.env → zod (only env reader)
  src/api/schemas.ts      # zod schemas mirroring openapi
  src/api/client.ts       # fetch wrappers, timeout, validation
  src/hooks/useAsync.ts   # tiny loading/error state hook
  src/hooks/useUrlState.ts
  src/components/App.tsx, ChangesView.tsx, ChangeDetail.tsx, TrendChart.tsx, FlakyView.tsx, StatusLabel.tsx
  src/format.ts           # number/date formatting
  src/csp.ts              # build-time CSP <meta> (connect-src = API origin)
  scripts/check-bundle-size.mjs  # initial-JS budget gate (Vite manifest, gzip)
  vercel.json             # security headers, immutable asset caching
  eslint.config.js        # typescript-eslint strictTypeChecked + react-hooks
  test/*.test.ts(x), test/setup.ts  # setup stubs ResizeObserver (absent in jsdom)
```

## 5. API

Consumes `GET /v1/changes`, `GET /v1/changes/{id}/builds`, `GET /v1/flaky-tests` (openapi).

## 6. Data model

Client-side types inferred from zod schemas. Nothing persisted (no localStorage).

## 7. Configuration

| Variable | Type | Required | Example |
|---|---|---|---|
| `VITE_API_BASE_URL` | https URL (http for localhost) | yes | `https://gatekeeper-worker.example.workers.dev` |

Build-time only (public value, not a secret).

## 8. Security

React escaping only (no `dangerouslySetInnerHTML`); responses validated with zod (API10).
CSP in two layers, both enforced by the browser:
- `dashboard/vercel.json` header: `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'`
  (Gravity UI injects inline styles), `connect-src 'self' https:`, `frame-ancestors 'none'`,
  `object-src 'none'`, `base-uri 'self'`, `form-action 'none'`; plus HSTS, `nosniff`,
  `Referrer-Policy: no-referrer`, `X-Frame-Options: DENY`, `Permissions-Policy`.
- build-time `<meta>` CSP from `VITE_API_BASE_URL` (`src/csp.ts`, Vite plugin):
  `connect-src 'self' <worker origin>`, so the effective connect-src is the Worker only.
  The build fails if `VITE_API_BASE_URL` is missing or not https.

## 9. Performance

Budget: initial JS ≤ 350 kB gzip (checked by `pnpm --filter dashboard run size` in CI). The chart
view is lazy-loaded (`React.lazy`) so the charts bundle loads only on the detail view. Hashed assets
cached `immutable` (`vercel.json`). Measured 2026-12-03: initial JS 143 kB gzip; the lazy chart chunk
(~200 kB gzip) is excluded from the budget. Targets: LCP ≤ 2.5 s, INP ≤ 200 ms, CLS ≤ 0.1.

## 10. Tests

| ID | Level | Checks | Requirement | Status |
|---|---|---|---|---|
| UNIT-D1 | unit | client accepts valid payloads, rejects invalid ones | API10 | green |
| UNIT-D2 | unit | URLs built from base URL; change id encoded; non-2xx → typed error | client | green |
| UNIT-D3 | component | changes table rows, status labels, formats, "Load more" uses cursor | view 1 | green |
| UNIT-D4 | component | change detail shows builds table and gate info; error state | view 2 | green |
| UNIT-D5 | component | flaky list and empty state | view 3 | green |
| UNIT-D6 | unit | config rejects missing/invalid base URL | fail fast | green |
| SEC-UI1 | security | build-time CSP limits connect-src to the API origin; rejects non-https / injected values | T18 | green |

## 11. Workflows

Jenkins stage `Dashboard`: lint, typecheck, test, build, bundle size. Deploy: Vercel project with root
`dashboard/`, build `pnpm run build`, output `dist`.

## 12. Observability

Errors are shown in the UI with the `trace_id` from the problem response so they can be found in
Sentry/API logs. (Browser Sentry SDK not added: minimal scope; can be added later.)

## 13. Changelog

| Date | Change | Why | Ref |
|---|---|---|---|
| 2026-12-03 | Initial version | milestone 5 | initial commit |
| 2026-12-03 | Legacy Table + optional peers; trend chart point markers (single build visible); derived loading state (no setState in effects); two-layer CSP with SEC-UI1; bundle-size script; vercel.json; all tests green | spec/code sync after implementation | uncommitted |
