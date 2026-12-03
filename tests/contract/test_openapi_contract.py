"""CON-A1, CON-A2: the code matches api/openapi.yaml (schema-first). CON-C1: gate thresholds."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import BaseModel

from api import schemas
from api.app import create_app
from gatekeeper import models
from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parent.parent.parent
CONTRACT: dict[str, Any] = yaml.safe_load((ROOT / "api" / "openapi.yaml").read_text(encoding="utf-8"))
HTTP_METHODS = {"get", "post", "put", "patch", "delete"}


def contract_operations() -> set[tuple[str, str]]:
    return {
        (path, method)
        for path, item in CONTRACT["paths"].items()
        for method in item
        if method in HTTP_METHODS
    }


# CON-A1
def test_routes_match_contract() -> None:
    app = create_app(make_settings(api_docs_enabled=True, diagnostics_enabled=True))
    generated = app.openapi()
    code_operations = {
        (path, method)
        for path, item in generated["paths"].items()
        for method in item
        if method in HTTP_METHODS
    }
    assert code_operations == contract_operations()


def test_contract_documents_problem_responses_for_every_v1_route() -> None:
    for path, item in CONTRACT["paths"].items():
        if not path.startswith("/v1/"):
            continue
        for method, operation in item.items():
            assert "401" in operation["responses"], f"{method} {path} must document 401"


# CON-A2
@pytest.mark.parametrize(
    ("schema_name", "model"),
    [
        ("Report", models.Report),
        ("BuildIn", models.BuildIn),
        ("TestResultIn", models.TestResultIn),
        ("IngestResult", schemas.IngestResult),
        ("TestCounts", schemas.TestCounts),
        ("Build", schemas.Build),
        ("ChangeSummary", schemas.ChangeSummary),
        ("ChangePage", schemas.ChangePage),
        ("ChangeBuilds", schemas.ChangeBuilds),
        ("FlakyTest", schemas.FlakyTest),
        ("FlakyTests", schemas.FlakyTests),
        ("Health", schemas.Health),
    ],
)
def test_model_fields_match_contract(schema_name: str, model: type[BaseModel]) -> None:
    contract = CONTRACT["components"]["schemas"][schema_name]
    assert set(model.model_fields) == set(contract["properties"])
    required = {name for name, f in model.model_fields.items() if f.is_required()}
    # Response DTOs always send every field; request models may have optional fields.
    assert required <= set(contract.get("required", []))
    assert model.model_config.get("extra") == "forbid" or schema_name not in {
        "Report",
        "BuildIn",
        "TestResultIn",
    }


def test_enums_match_contract() -> None:
    schemas_ = CONTRACT["components"]["schemas"]
    assert {e.value for e in models.BuildStatus} == set(schemas_["BuildStatus"]["enum"])
    assert {e.value for e in models.TestOutcome} == set(schemas_["TestOutcome"]["enum"])


# CON-C1
def test_quality_gate_thresholds_match_spec() -> None:
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert pyproject["tool"]["pylint"]["main"]["fail-under"] == 9.0
    assert pyproject["tool"]["coverage"]["report"]["fail_under"] == 80
    jenkinsfile = (ROOT / "Jenkinsfile").read_text(encoding="utf-8")
    # thresholds live in pyproject.toml only; the pipeline must not hard-code different values
    assert "--fail-under" not in jenkinsfile
    assert "--cov-fail-under" not in jenkinsfile
    assert "--output-format=json2:pylint.json" in jenkinsfile
