"""Build a report from CI artefacts and send it to the Worker."""

import json
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from gatekeeper.config import UploaderSettings
from gatekeeper.constants import SCHEMA_VERSION
from gatekeeper.models import BuildIn, BuildStatus, Report
from gatekeeper.parsers import parse_cobertura, parse_junit, parse_pylint_json2
from gatekeeper.signing import sign

REPORTS_PATH = "/v1/reports"
_RETRY_BASE_DELAY_S = 1.0
_SERVER_ERROR = 500


@dataclass(frozen=True)
class BuildMeta:
    external_id: str
    change_id: str
    patchset: int
    commit_sha: str
    status: BuildStatus
    duration_s: float


@dataclass(frozen=True)
class Artifacts:
    pylint: Path | None = None
    junit: Path | None = None
    coverage: Path | None = None


@dataclass(frozen=True)
class UploadResult:
    status: int
    build_id: str
    created: bool


class UploadError(Exception):
    """The report could not be delivered."""


def build_report(meta: BuildMeta, artifacts: Artifacts) -> Report:
    """Parse the artefacts and combine them with the build metadata (validated by the model)."""
    return Report(
        schema_version=SCHEMA_VERSION,
        build=BuildIn(
            external_id=meta.external_id,
            change_id=meta.change_id,
            patchset=meta.patchset,
            commit_sha=meta.commit_sha,
            status=meta.status,
            pylint_score=parse_pylint_json2(artifacts.pylint),
            coverage=parse_cobertura(artifacts.coverage),
            duration_s=meta.duration_s,
        ),
        tests=parse_junit(artifacts.junit),
    )


def serialize(report: Report) -> bytes:
    return report.model_dump_json().encode()


def _post(url: str, body: bytes, headers: dict[str, str], timeout_s: float) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")  # noqa: S310 - scheme validated in config
    try:
        with urllib.request.urlopen(request, timeout=timeout_s) as response:  # noqa: S310 - scheme validated in config
            return int(response.status), response.read()
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, exc.read()
        finally:
            exc.close()


def send_report(report: Report, settings: UploaderSettings) -> UploadResult:
    """POST the signed report; retry network errors and 5xx with exponential backoff, never 4xx."""
    body = serialize(report)
    url = settings.gatekeeper_url + REPORTS_PATH
    last_problem = "no attempt made"
    for attempt in range(1, settings.upload_attempts + 1):
        headers = sign(settings.report_hmac_secret.get_secret_value(), body, now=int(time.time()))
        headers["Content-Type"] = "application/json"
        try:
            status, payload = _post(url, body, headers, settings.upload_timeout_s)
        except (urllib.error.URLError, TimeoutError, ConnectionError) as exc:
            last_problem = f"network error: {type(exc).__name__}"
        else:
            if status < _SERVER_ERROR:
                print(f"upload attempt {attempt}: HTTP {status}", file=sys.stderr)
                return _result(status, payload)
            last_problem = f"HTTP {status}"
        print(f"upload attempt {attempt}: {last_problem}", file=sys.stderr)
        if attempt < settings.upload_attempts:
            time.sleep(_RETRY_BASE_DELAY_S * 2 ** (attempt - 1))
    raise UploadError(f"giving up after {settings.upload_attempts} attempts ({last_problem})")


def _result(status: int, payload: bytes) -> UploadResult:
    try:
        data = json.loads(payload or b"{}")
    except json.JSONDecodeError:
        data = {}
    if status not in {200, 201}:
        title = data.get("title", "") if isinstance(data, dict) else ""
        raise UploadError(f"rejected with HTTP {status} {title}".strip())
    return UploadResult(
        status=status, build_id=str(data.get("build_id", "")), created=bool(data.get("created"))
    )
