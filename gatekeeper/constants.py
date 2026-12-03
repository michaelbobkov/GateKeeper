"""Domain constants shared by the uploader and the API (not environment settings)."""

from typing import Final

SCHEMA_VERSION: Final = 1

TIMESTAMP_HEADER: Final = "X-Gatekeeper-Timestamp"
SIGNATURE_HEADER: Final = "X-Gatekeeper-Signature"
FORWARD_TOKEN_HEADER: Final = "X-Gatekeeper-Forward-Token"  # noqa: S105  # a header name, not a secret
REQUEST_ID_HEADER: Final = "X-Request-Id"
# Only these request headers may reach Sentry (never the forward token or signature).
SENTRY_REQUEST_HEADERS: Final = ("user-agent", "content-type", "content-length", "x-request-id")
SIGNATURE_PREFIX: Final = "sha256="

CHANGE_ID_PATTERN: Final = r"^I[0-9a-f]{40}$"
COMMIT_SHA_PATTERN: Final = r"^[0-9a-f]{40}$"
EXTERNAL_ID_PATTERN: Final = r"^[A-Za-z0-9._:/-]{1,200}$"

MAX_TESTS_PER_REPORT: Final = 20_000
MAX_TEST_NAME_LENGTH: Final = 1000
MAX_PATCHSET: Final = 100_000
MAX_DURATION_S: Final = 86_400.0
MAX_PYLINT_SCORE: Final = 10.0
MAX_COVERAGE: Final = 100.0
MIN_SECRET_LENGTH: Final = 32
