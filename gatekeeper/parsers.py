"""Parsers for CI artefacts: Pylint json2, JUnit XML (pytest), Cobertura XML (coverage.py).

A missing file means "not measured" (None / no tests). A file that exists but cannot be used raises
ArtifactError. XML is parsed with defusedxml (threat T6: entity expansion, external entities).
"""

import json
import math
from pathlib import Path
from xml.etree.ElementTree import Element

from defusedxml import DefusedXmlException
from defusedxml.ElementTree import ParseError
from defusedxml.ElementTree import parse as safe_parse

from gatekeeper.constants import MAX_COVERAGE, MAX_DURATION_S, MAX_PYLINT_SCORE
from gatekeeper.models import TestOutcome, TestResultIn


class ArtifactError(Exception):
    """A CI artefact exists but cannot be used."""


def _exists(path: Path | None) -> bool:
    return path is not None and path.is_file()


def _read_xml_root(path: Path, kind: str) -> Element:
    try:
        root = safe_parse(path).getroot()
    except DefusedXmlException as exc:
        raise ArtifactError(f"{kind}: unsafe XML rejected ({type(exc).__name__})") from exc
    except ParseError as exc:
        raise ArtifactError(f"{kind}: malformed XML ({exc})") from exc
    if root is None:
        raise ArtifactError(f"{kind}: empty XML document")
    return root


def _clamp(value: float, upper: float) -> float:
    return min(max(value, 0.0), upper)


def parse_pylint_json2(path: Path | None) -> float | None:
    """Score from ``pylint --output-format=json2`` (``statistics.score``), clamped to 0-10."""
    if path is None or not _exists(path):
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ArtifactError(f"pylint: invalid JSON in {path.name}") from exc
    score = data.get("statistics", {}).get("score") if isinstance(data, dict) else None
    if not isinstance(score, int | float) or isinstance(score, bool) or not math.isfinite(score):
        raise ArtifactError("pylint: no statistics.score - run pylint with --output-format=json2")
    return round(_clamp(float(score), MAX_PYLINT_SCORE), 2)


def _duration(raw: str | None) -> float:
    try:
        value = float(raw) if raw is not None else 0.0
    except ValueError:
        return 0.0
    return _clamp(value, MAX_DURATION_S) if math.isfinite(value) else 0.0


def _outcome(case: Element) -> TestOutcome:
    if case.find("failure") is not None:
        return TestOutcome.FAILED
    if case.find("error") is not None:
        return TestOutcome.ERROR
    if case.find("skipped") is not None:
        return TestOutcome.SKIPPED
    return TestOutcome.PASSED


def parse_junit(path: Path | None) -> list[TestResultIn]:
    """Test cases from a JUnit XML report (``<testsuites>`` or a single ``<testsuite>`` root)."""
    if path is None or not _exists(path):
        return []
    root = _read_xml_root(path, "JUnit")
    if root.tag not in {"testsuites", "testsuite"}:
        raise ArtifactError(f"JUnit: unexpected root element <{root.tag}>")
    results: list[TestResultIn] = []
    for case in root.iter("testcase"):
        classname, name = case.get("classname"), case.get("name", "")
        full_name = f"{classname}::{name}" if classname else name
        results.append(
            TestResultIn(name=full_name, outcome=_outcome(case), duration_s=_duration(case.get("time")))
        )
    return results


def parse_cobertura(path: Path | None) -> float | None:
    """Line coverage in percent from a Cobertura report (``coverage xml``)."""
    if path is None or not _exists(path):
        return None
    root = _read_xml_root(path, "Cobertura")
    raw = root.get("line-rate")
    if root.tag != "coverage" or raw is None:
        raise ArtifactError("Cobertura: <coverage line-rate=...> not found")
    try:
        rate = float(raw)
    except ValueError as exc:
        raise ArtifactError(f"Cobertura: invalid line-rate {raw!r}") from exc
    if not math.isfinite(rate):
        raise ArtifactError(f"Cobertura: invalid line-rate {raw!r}")
    return round(_clamp(rate * 100, MAX_COVERAGE), 2)
