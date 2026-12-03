"""UNIT-U1, UNIT-U3, UNIT-U5: CI artefact parsers (spec uploader.md §6)."""

from pathlib import Path

import pytest

from gatekeeper.models import TestOutcome
from gatekeeper.parsers import ArtifactError, parse_cobertura, parse_junit, parse_pylint_json2

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


# UNIT-U1
def test_pylint_score_is_read_from_json2_statistics() -> None:
    assert parse_pylint_json2(FIXTURES / "pylint.json") == pytest.approx(9.67)


def test_pylint_missing_file_means_not_measured(tmp_path: Path) -> None:
    assert parse_pylint_json2(tmp_path / "absent.json") is None
    assert parse_pylint_json2(None) is None


def test_pylint_invalid_json_is_an_error(tmp_path: Path) -> None:
    bad = tmp_path / "pylint.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ArtifactError, match=r"pylint"):
        parse_pylint_json2(bad)


def test_pylint_json_without_score_is_an_error(tmp_path: Path) -> None:
    old_format = tmp_path / "pylint.json"
    old_format.write_text("[]", encoding="utf-8")
    with pytest.raises(ArtifactError, match=r"json2"):
        parse_pylint_json2(old_format)


def test_pylint_score_is_clamped_to_0_10(tmp_path: Path) -> None:
    negative = tmp_path / "pylint.json"
    negative.write_text('{"messages": [], "statistics": {"score": -3.5}}', encoding="utf-8")
    assert parse_pylint_json2(negative) == 0.0


# UNIT-U3
def test_junit_outcomes_names_and_durations() -> None:
    results = parse_junit(FIXTURES / "pytest.xml")
    assert [(r.name, r.outcome) for r in results] == [
        ("tests.unit.test_parsers::test_ok", TestOutcome.PASSED),
        ("tests.unit.test_parsers::test_broken[case-1]", TestOutcome.FAILED),
        ("tests.unit.test_parsers::test_setup_error", TestOutcome.ERROR),
        ("tests.unit.test_parsers::test_later", TestOutcome.SKIPPED),
    ]
    assert results[1].duration_s == pytest.approx(0.02)


def test_junit_accepts_single_testsuite_root(tmp_path: Path) -> None:
    xml = tmp_path / "pytest.xml"
    xml.write_text(
        '<testsuite name="pytest"><testcase classname="m" name="t" time="1.5"/></testsuite>', encoding="utf-8"
    )
    [result] = parse_junit(xml)
    assert result.name == "m::t"
    assert result.duration_s == pytest.approx(1.5)


def test_junit_without_classname_uses_name_only(tmp_path: Path) -> None:
    xml = tmp_path / "pytest.xml"
    xml.write_text('<testsuite><testcase name="lonely" time="x"/></testsuite>', encoding="utf-8")
    [result] = parse_junit(xml)
    assert result.name == "lonely"
    assert result.duration_s == 0.0


def test_junit_missing_file_gives_no_tests(tmp_path: Path) -> None:
    assert parse_junit(tmp_path / "absent.xml") == []
    assert parse_junit(None) == []


def test_junit_malformed_xml_is_an_error(tmp_path: Path) -> None:
    xml = tmp_path / "pytest.xml"
    xml.write_text("<testsuite><testcase", encoding="utf-8")
    with pytest.raises(ArtifactError, match=r"JUnit"):
        parse_junit(xml)


def test_junit_unexpected_root_is_an_error(tmp_path: Path) -> None:
    xml = tmp_path / "pytest.xml"
    xml.write_text("<html/>", encoding="utf-8")
    with pytest.raises(ArtifactError, match=r"JUnit"):
        parse_junit(xml)


# UNIT-U5
def test_cobertura_line_rate_becomes_percent() -> None:
    assert parse_cobertura(FIXTURES / "coverage.xml") == pytest.approx(83.51)


def test_cobertura_missing_file_means_not_measured(tmp_path: Path) -> None:
    assert parse_cobertura(tmp_path / "absent.xml") is None
    assert parse_cobertura(None) is None


@pytest.mark.parametrize(
    "content", ["<coverage/>", '<coverage line-rate="abc"/>', '<other line-rate="0.5"/>']
)
def test_cobertura_invalid_is_an_error(tmp_path: Path, content: str) -> None:
    xml = tmp_path / "coverage.xml"
    xml.write_text(content, encoding="utf-8")
    with pytest.raises(ArtifactError, match=r"Cobertura"):
        parse_cobertura(xml)
