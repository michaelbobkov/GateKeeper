"""SEC-U1: CI artefacts with XML attacks are rejected (threat T6)."""

from pathlib import Path

import pytest

from gatekeeper.parsers import ArtifactError, parse_cobertura, parse_junit

BILLION_LAUGHS = """<?xml version="1.0"?>
<!DOCTYPE lolz [
 <!ENTITY lol "lol">
 <!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">
 <!ENTITY lol3 "&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;&lol2;">
]>
<testsuite><testcase classname="&lol3;" name="t"/></testsuite>"""

XXE = """<?xml version="1.0"?>
<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>
<coverage line-rate="0.5">&xxe;</coverage>"""


def test_entity_expansion_is_rejected(tmp_path: Path) -> None:
    xml = tmp_path / "pytest.xml"
    xml.write_text(BILLION_LAUGHS, encoding="utf-8")
    with pytest.raises(ArtifactError, match="unsafe XML"):
        parse_junit(xml)


def test_external_entity_is_rejected(tmp_path: Path) -> None:
    xml = tmp_path / "coverage.xml"
    xml.write_text(XXE, encoding="utf-8")
    with pytest.raises(ArtifactError, match="unsafe XML"):
        parse_cobertura(xml)
