# ADR 0001: Modular monolith and minimal services

Date: 2026-12-03. Status: accepted.

## Context

The plan lists an API, a parser/uploader, a Worker, a dashboard, a database, Gerrit and Jenkins.

## Decision

- One Python package repository with two entry points: `gatekeeper` (uploader CLI, report model,
  signing) and `api` (FastAPI). Both share the report model and signing code, so the wire format
  cannot drift between producer and consumer.
- The Worker and the dashboard are separate only because they run on different platforms
  (Cloudflare edge, static CDN). They share no code with Python; the contract is `api/openapi.yaml`.
- No cache, queue or broker: 1 report/s and small reads do not need them. Postgres indexes cover the
  read paths (see api spec §9).
- JS packages live in one pnpm workspace (`worker`, `dashboard`) with one lockfile.

## Alternatives

- Parse XML on the server: rejected, it moves XML attack surface onto the public API and makes the
  payload larger.
- Supabase PostgREST directly from the dashboard: rejected, it exposes the DB API publicly and needs
  RLS policies for anonymous reads; one FastAPI service is simpler to secure and monitor.

## Consequences

The API bundle on Vercel contains the uploader module (a few kB); acceptable.
