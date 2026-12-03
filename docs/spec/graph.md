# Service graph

Last updated: 2026-12-03. Every arrow is described in the specs of both services it connects.

```mermaid
graph LR
  Dev[developer git push] -->|SSH refs/for/main| Gerrit[ci: Gerrit]
  Gerrit -->|stream-events SSH| Jenkins[ci: Jenkins]
  Jenkins -->|SSH review Verified +1/-1| Gerrit
  Jenkins -->|runs CLI| Uploader[uploader]
  Uploader -->|HTTPS POST /v1/reports, HMAC| Worker[worker: Cloudflare]
  Browser[dashboard SPA in browser] -->|HTTPS GET /v1/*, CORS| Worker
  Vercel[(Vercel CDN)] -->|static assets| Browser
  Worker -->|HTTPS + forward token| API[api: FastAPI on Vercel]
  API -->|SQL over TLS, role gatekeeper_api| DB[(Supabase Postgres)]
  API -->|HTTPS SDK| Sentry[Sentry]
```

| From | To | Protocol | Sync | Auth | Why |
|---|---|---|---|---|---|
| Gerrit | Jenkins | SSH stream-events | async | SSH key of Jenkins user | trigger build on new patchset |
| Jenkins | Gerrit | SSH `gerrit review` | sync | SSH key | Verified vote |
| uploader | worker | HTTPS POST | sync | HMAC-SHA256 + timestamp | deliver report |
| dashboard (browser) | worker | HTTPS GET | sync | none (optionally Cloudflare Access) | read data |
| worker | api | HTTPS | sync | forward token (+ original HMAC for ingest) | single trusted path to API |
| api | database | Postgres TLS | sync | login role granted `gatekeeper_api` | storage |
| api | Sentry | HTTPS | async (SDK queue) | DSN | errors, traces, logs |

Rules check: no cycles between services (Jenkins↔Gerrit is the standard trigger/vote pair of one CI
system); longest synchronous chain is 2 hops (browser → worker → api → db counts the DB as storage).
