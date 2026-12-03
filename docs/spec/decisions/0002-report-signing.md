# ADR 0002: Report signing and Worker-only API access

Date: 2026-12-03. Status: accepted.

## Decision

**Report signature.** `signature = HMAC-SHA256(REPORT_HMAC_SECRET, f"{timestamp}.{raw_body}")`, hex.
Headers: `X-Gatekeeper-Timestamp` (unix seconds, integer) and `X-Gatekeeper-Signature: sha256=<hex>`.
A request is valid if the signature matches (constant-time compare) and
`|now - timestamp| <= SIGNATURE_MAX_AGE_S` (300). The secret has at least 32 bytes.

- Signing the timestamp prevents replays older than 5 minutes; replays inside the window are harmless
  because ingest is idempotent on `build.external_id` (unique).
- HMAC from the standard libraries (Python `hmac`, Web Crypto `crypto.subtle`), no custom crypto.

**Worker-only access.** The Worker is the only public entry point. It forwards to the API with
`X-Gatekeeper-Forward-Token: <WORKER_FORWARD_TOKEN>`. The API rejects any `/v1/*` request without the
correct token (401, constant-time compare). The API re-verifies the HMAC on ingest (defence in depth:
a leaked forward token alone cannot write data).

**Reads.** Read endpoints have no user authentication in code. Quality data (change IDs, test names,
scores) is internal but not secret. If it must be private, put Cloudflare Access (Zero Trust) in front
of the Worker read routes and the dashboard: configuration only, no code change.

## Alternatives

- mTLS between Worker and Vercel: not supported by Vercel Functions for inbound traffic.
- JWT/OIDC for Jenkins: needs an IdP for one machine client; HMAC is simpler and standard for webhooks.
- Asymmetric signatures (Ed25519): better key separation, but both ends are ours; HMAC is enough.

## Consequences

Two secrets to rotate (`REPORT_HMAC_SECRET` in Jenkins + Worker + API, `WORKER_FORWARD_TOKEN` in
Worker + API). Each holds one value, so a rotation leaves a short window in which uploads are rejected.
The Jenkins vote does not depend on the upload; only the dashboard misses those reports. Accepted for
now; dual-secret verification can be added if rotations become frequent.
