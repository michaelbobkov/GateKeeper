# Service: uploader

## 1. Purpose

Command-line tool `gatekeeper` run by Jenkins in the `post { always }` block. It reads the CI
artefacts, builds one JSON report, signs it and sends it to the Worker.

- `gatekeeper build-report` – parse artefacts and print the report JSON (no network, no secret).
- `gatekeeper upload` – parse, sign and POST; exit code 0 on 200/201, 1 on any other outcome.

Inputs: Pylint `json2` output (`pylint.json`), pytest JUnit XML (`pytest.xml`), Cobertura XML
(`coverage.xml`), and build metadata from Jenkins (`--external-id`, `--change-id`, `--patchset`,
`--commit-sha`, `--status`, `--duration-s`). Missing artefact files are allowed (e.g. lint crashed):
score/coverage become `null`, tests an empty list.

It does **not** decide gates (Jenkins does), store data, or talk to Gerrit.

## 2. Connections

| Direction | Service | Protocol | Purpose | Sync | Auth |
|---|---|---|---|---|---|
| outbound | worker | HTTPS POST `/v1/reports` | deliver report | sync, timeout 10 s, no retry on 4xx, up to 3 attempts with backoff on network/5xx | HMAC-SHA256 |
| inbound | ci (Jenkins) | process call | run in pipeline | sync | Jenkins credentials binding injects the secret |

```mermaid
graph LR
  Jenkins -->|runs| Uploader[uploader] -->|HTTPS + HMAC| Worker
```

## 3. Technologies and libraries

| Name | Version | Why | Checked |
|---|---|---|---|
| Python stdlib (`hmac`, `hashlib`, `json`, `urllib.request`, `argparse`) | 3.14 | signing, HTTP, CLI | – |
| pydantic / pydantic-settings | 2.14.4 / 2.16.4 | report model (shared with API), typed config | 2026-12-03, PyPI; `uv.lock` |
| defusedxml | 0.7.1 | safe XML parsing (XXE, entity bombs) | same |

No HTTP client library: one POST is covered by `urllib.request`, scheme restricted to https/http-localhost.

## 4. Project structure

```text
gatekeeper/
  __init__.py
  py.typed
  constants.py  # header names, schema version, domain limits
  config.py     # UploaderSettings - only env reader of the CLI
  models.py     # Report, BuildIn, TestResultIn (pydantic) - shared with api
  parsers.py    # pylint json2, JUnit XML, Cobertura XML → model fields
  signing.py    # sign() / verify() - shared with api
  uploader.py   # build_report(), send_report() with retries
  cli.py        # argparse entry point `gatekeeper`
```

## 5. API

CLI (no network API of its own):

```text
gatekeeper build-report --external-id ID --change-id I… --patchset N --commit-sha SHA
                        --status {passed,failed} --duration-s S
                        [--pylint pylint.json] [--junit pytest.xml] [--coverage coverage.xml]
gatekeeper upload       (same options)
```

Wire format: `Report` in `api/openapi.yaml`; headers per ADR 0002.

## 6. Data model

`Report { schema_version: 1, build: BuildIn, tests: [TestResultIn] }` – see openapi. Test name =
`"{classname}::{name}"` from JUnit; outcome: `<failure>` → failed, `<error>` → error, `<skipped>` →
skipped, else passed. Coverage = `line-rate × 100` rounded to 2 decimals. Score = `statistics.score`
from json2, clamped to 0–10. No data stored.

## 7. Configuration

| Variable | Type | Required | Example |
|---|---|---|---|
| `GATEKEEPER_URL` | URL, https (http only for localhost) | for `upload` | `https://gatekeeper-worker.example.workers.dev` |
| `REPORT_HMAC_SECRET` | secret, ≥ 32 chars | for `upload` | – (Jenkins credential) |
| `UPLOAD_TIMEOUT_S` | float 1–60 | no | 10 |
| `UPLOAD_ATTEMPTS` | int 1–5 | no | 3 |

## 8. Security

T6 (defusedxml), T11 (secret is `SecretStr`, never printed), T15 (https only). Report sizes are
checked against the same limits as the API before sending.

## 9. Performance

Streams nothing; artefacts are small (≤ a few MB). JUnit parsing is linear. One HTTP request.

## 10. Tests

| ID | Level | Checks | Requirement | Status |
|---|---|---|---|---|
| UNIT-U1 | unit | json2 score parsed; missing file → `None`; invalid JSON → error | score | green |
| UNIT-U3 | unit | JUnit outcomes, names, durations, `<testsuites>` and `<testsuite>` roots | tests | green |
| UNIT-U5 | unit | Cobertura `line-rate` → percent; missing file → `None` | coverage | green |
| UNIT-U6 | unit | report model rejects bad change id / sha / limits | wire format | green |
| UNIT-U7 | unit | `sign()` matches a known HMAC vector and header format | ADR 0002 | green |
| UNIT-U8 | unit | `verify()` accepts valid; rejects wrong sig, malformed header, stale/future ts | ADR 0002 | green |
| UNIT-U9 | unit | CLI `upload` against a local HTTP server: signed body sent, exit 0 on 201/200, 1 on 4xx; retries 5xx | upload | green |
| UNIT-U10 | unit | `build-report` prints valid JSON without secrets | CLI | green |
| SEC-U1 | security | entity-expansion and XXE XML rejected with a clear error | T6 | green |
| SEC-U2 | security | secret never appears in output, logs, `repr(settings)` | T11 | green |
| SEC-U3 | security | `http://` URL rejected unless host is localhost/127.0.0.1 | T15 | green |

## 11. Workflows

Runs in `Jenkinsfile` stage `Upload` (post always). Tested in the `Test` stage.

## 12. Observability

Prints one line per attempt to stderr (`status`, `attempt`, `build_id`); Jenkins console keeps it.

## 13. Changelog

| Date | Change | Why | Ref |
|---|---|---|---|
| 2026-12-03 | Initial version | milestone 1, 4 | initial commit |
| 2026-12-03 | Tests green; empty XML document rejected explicitly (`ArtifactError`); verified against real pylint json2 / pytest / coverage artefacts | spec/code sync after implementation | uncommitted |
