#!/usr/bin/env sh
# SCA for Python: audit the exact locked dependency set (runtime + dev) with pip-audit.
set -eu
tmp="$(mktemp)"
trap 'rm -f "$tmp"' EXIT
uv export --frozen --all-groups --no-emit-project --format requirements.txt --output-file "$tmp" >/dev/null
uv run pip-audit --strict --disable-pip --require-hashes --requirement "$tmp"
