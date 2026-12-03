"""`gatekeeper` command-line entry point (spec: docs/spec/services/uploader.md §5).

Exit codes: 0 success, 1 upload failed, 2 invalid input or configuration.
"""

import argparse
import sys
from pathlib import Path

from pydantic import ValidationError

from gatekeeper.config import UploaderSettings
from gatekeeper.models import BuildStatus
from gatekeeper.parsers import ArtifactError
from gatekeeper.uploader import Artifacts, BuildMeta, UploadError, build_report, send_report, serialize

EXIT_OK = 0
EXIT_UPLOAD_FAILED = 1
EXIT_INVALID = 2


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="gatekeeper", description="Build and upload CI quality reports.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("build-report", "print the report JSON (no network)"),
        ("upload", "sign and send the report to GATEKEEPER_URL"),
    ):
        cmd = commands.add_parser(name, help=help_text)
        cmd.add_argument("--external-id", required=True, help="unique build id, e.g. Jenkins BUILD_TAG")
        cmd.add_argument("--change-id", required=True, help="Gerrit Change-Id (I + 40 hex)")
        cmd.add_argument("--patchset", required=True, type=int)
        cmd.add_argument("--commit-sha", required=True)
        cmd.add_argument("--status", required=True, choices=[s.value for s in BuildStatus])
        cmd.add_argument("--duration-s", required=True, type=float)
        cmd.add_argument("--pylint", type=Path, help="pylint --output-format=json2 file")
        cmd.add_argument("--junit", type=Path, help="pytest --junitxml file")
        cmd.add_argument("--coverage", type=Path, help="coverage xml (Cobertura) file")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    meta = BuildMeta(
        external_id=args.external_id,
        change_id=args.change_id,
        patchset=args.patchset,
        commit_sha=args.commit_sha,
        status=BuildStatus(args.status),
        duration_s=args.duration_s,
    )
    try:
        report = build_report(meta, Artifacts(pylint=args.pylint, junit=args.junit, coverage=args.coverage))
    except ArtifactError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INVALID
    except ValidationError as exc:
        print(f"error: invalid build data: {exc.error_count()} problem(s)\n{exc}", file=sys.stderr)
        return EXIT_INVALID

    if args.command == "build-report":
        sys.stdout.write(serialize(report).decode() + "\n")
        return EXIT_OK

    try:
        settings = UploaderSettings()
    except ValidationError as exc:
        fields = ", ".join(str(err["loc"][0]).upper() for err in exc.errors() if err["loc"])
        print(f"error: invalid configuration: {fields}", file=sys.stderr)
        return EXIT_INVALID

    try:
        result = send_report(report, settings)
    except UploadError as exc:
        print(f"error: upload failed: {exc}", file=sys.stderr)
        return EXIT_UPLOAD_FAILED
    state = "stored" if result.created else "already stored"
    print(f"report {state}: build_id={result.build_id}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
