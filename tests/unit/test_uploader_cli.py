"""UNIT-U9, UNIT-U10 (CLI and upload) and SEC-U2, SEC-U3 (secret handling, URL policy)."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from pydantic import ValidationError

from gatekeeper.cli import main
from gatekeeper.config import UploaderSettings
from gatekeeper.signing import verify
from tests.conftest import CHANGE_A, SHA_1

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
SECRET = "u" * 40


@dataclass
class FakeWorker:
    responses: list[tuple[int, dict[str, object]]]
    received: list[tuple[dict[str, str], bytes]] = field(default_factory=list)
    url: str = ""


@pytest.fixture
def fake_worker() -> Iterator[FakeWorker]:
    state = FakeWorker(responses=[])

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers["Content-Length"]))
            state.received.append((dict(self.headers.items()), body))
            status, payload = state.responses.pop(0) if state.responses else (500, {})
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - stdlib signature
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    state.url = f"http://127.0.0.1:{server.server_address[1]}"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield state
    server.shutdown()
    server.server_close()


def cli_args(command: str) -> list[str]:
    return [
        command,
        "--external-id", "jenkins-gatekeeper-7",
        "--change-id", CHANGE_A,
        "--patchset", "2",
        "--commit-sha", SHA_1,
        "--status", "failed",
        "--duration-s", "61.5",
        "--pylint", str(FIXTURES / "pylint.json"),
        "--junit", str(FIXTURES / "pytest.xml"),
        "--coverage", str(FIXTURES / "coverage.xml"),
    ]  # fmt: skip


@pytest.fixture
def upload_env(monkeypatch: pytest.MonkeyPatch, fake_worker: FakeWorker, tmp_path: Path) -> FakeWorker:
    monkeypatch.chdir(tmp_path)  # no stray .env is picked up
    monkeypatch.setenv("GATEKEEPER_URL", fake_worker.url)
    monkeypatch.setenv("REPORT_HMAC_SECRET", SECRET)
    monkeypatch.setenv("UPLOAD_TIMEOUT_S", "2")
    return fake_worker


# UNIT-U10
def test_build_report_prints_report_json(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("REPORT_HMAC_SECRET", raising=False)
    assert main(cli_args("build-report")) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    assert report["build"]["pylint_score"] == pytest.approx(9.67)
    assert report["build"]["coverage"] == pytest.approx(83.51)
    assert report["build"]["status"] == "failed"
    assert len(report["tests"]) == 4


def test_missing_artifacts_still_build_a_report(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    args = [
        a if not a.endswith((".json", ".xml")) else str(tmp_path / "missing")
        for a in cli_args("build-report")
    ]
    assert main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["build"]["pylint_score"] is None
    assert report["build"]["coverage"] is None
    assert report["tests"] == []


def test_bad_artifact_exits_with_error(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    broken = tmp_path / "pylint.json"
    broken.write_text("{", encoding="utf-8")
    args = cli_args("build-report")
    args[args.index("--pylint") + 1] = str(broken)
    assert main(args) == 2
    assert "pylint" in capsys.readouterr().err


# UNIT-U9
def test_upload_sends_signed_report(upload_env: FakeWorker, capsys: pytest.CaptureFixture[str]) -> None:
    upload_env.responses.append((201, {"build_id": "17", "created": True}))
    assert main(cli_args("upload")) == 0
    [(headers, body)] = upload_env.received
    verify(
        SECRET,
        body,
        headers["X-Gatekeeper-Timestamp"],
        headers["X-Gatekeeper-Signature"],
        now=int(headers["X-Gatekeeper-Timestamp"]),
        max_age_s=300,
    )
    assert headers["Content-Type"] == "application/json"
    assert json.loads(body)["build"]["external_id"] == "jenkins-gatekeeper-7"
    assert "17" in capsys.readouterr().err


def test_upload_duplicate_is_success(upload_env: FakeWorker) -> None:
    upload_env.responses.append((200, {"build_id": "17", "created": False}))
    assert main(cli_args("upload")) == 0


def test_upload_client_error_is_not_retried(upload_env: FakeWorker) -> None:
    upload_env.responses.append((401, {"title": "Unauthorized"}))
    assert main(cli_args("upload")) == 1
    assert len(upload_env.received) == 1


def test_upload_retries_server_errors(upload_env: FakeWorker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("gatekeeper.uploader.time.sleep", lambda _s: None)
    upload_env.responses.extend([(502, {}), (503, {}), (201, {"build_id": "1", "created": True})])
    assert main(cli_args("upload")) == 0
    assert len(upload_env.received) == 3


def test_upload_gives_up_after_attempts(upload_env: FakeWorker, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("gatekeeper.uploader.time.sleep", lambda _s: None)
    upload_env.responses.extend([(500, {})] * 3)
    assert main(cli_args("upload")) == 1
    assert len(upload_env.received) == 3


def test_upload_unreachable_host_fails(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("gatekeeper.uploader.time.sleep", lambda _s: None)
    monkeypatch.setenv("GATEKEEPER_URL", "http://127.0.0.1:1")
    monkeypatch.setenv("REPORT_HMAC_SECRET", SECRET)
    assert main(cli_args("upload")) == 1


def test_upload_without_config_fails_fast(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GATEKEEPER_URL", raising=False)
    monkeypatch.delenv("REPORT_HMAC_SECRET", raising=False)
    assert main(cli_args("upload")) == 2
    assert "configuration" in capsys.readouterr().err.lower()


# SEC-U2
def test_secret_never_printed(upload_env: FakeWorker, capsys: pytest.CaptureFixture[str]) -> None:
    upload_env.responses.append((401, {"detail": "bad"}))
    main(cli_args("upload"))
    out = capsys.readouterr()
    assert SECRET not in out.out
    assert SECRET not in out.err
    settings = UploaderSettings(_env_file=None, gatekeeper_url="https://x.example", report_hmac_secret=SECRET)
    assert SECRET not in repr(settings)
    assert SECRET not in str(settings.model_dump())


def test_short_secret_is_rejected() -> None:
    with pytest.raises(ValidationError):
        UploaderSettings(_env_file=None, gatekeeper_url="https://x.example", report_hmac_secret="short")


# SEC-U3
@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://gatekeeper.example.workers.dev", True),
        ("http://localhost:8787", True),
        ("http://127.0.0.1:8787", True),
        ("http://gatekeeper.example.com", False),
        ("ftp://gatekeeper.example.com", False),
        ("file:///etc/passwd", False),
    ],
)
def test_url_policy(url: str, ok: bool) -> None:
    def build() -> UploaderSettings:
        return UploaderSettings(_env_file=None, gatekeeper_url=url, report_hmac_secret=SECRET)

    if ok:
        assert build().gatekeeper_url.startswith(url.split(":", 1)[0])
    else:
        with pytest.raises(ValidationError):
            build()
