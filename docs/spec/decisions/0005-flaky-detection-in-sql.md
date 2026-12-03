# ADR 0005: Flaky-test detection in SQL

Date: 2026-12-03. Status: accepted.

## Decision

The flaky rule (same `test_name`, same `commit_sha`, at least one `passed` and at least one `failed`
or `error`) is one SQL query in `api/repository.py`, limited to builds from the last
`FLAKY_WINDOW_DAYS` (default 30). `skipped` is neither pass nor fail.

## Why

A single implementation close to the data: no full-table transfer to Python, no drift between two
implementations. It is covered by integration tests against real Postgres.

## Alternatives

Pure-Python function over all rows (plan said "flaky-test logic in gatekeeper/"): easy to unit test,
but needs to load all results for the window; rejected for performance.
