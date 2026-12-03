"""Report wire format (contract: api/openapi.yaml #/components/schemas/Report)."""

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from gatekeeper import constants as c


class BuildStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"


class TestOutcome(StrEnum):
    __test__ = False

    PASSED = "passed"
    FAILED = "failed"
    ERROR = "error"
    SKIPPED = "skipped"


Duration = Annotated[float, Field(ge=0, le=c.MAX_DURATION_S)]


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class BuildIn(_StrictModel):
    external_id: Annotated[str, Field(pattern=c.EXTERNAL_ID_PATTERN)]
    change_id: Annotated[str, Field(pattern=c.CHANGE_ID_PATTERN)]
    patchset: Annotated[int, Field(ge=1, le=c.MAX_PATCHSET)]
    commit_sha: Annotated[str, Field(pattern=c.COMMIT_SHA_PATTERN)]
    status: BuildStatus
    pylint_score: Annotated[float, Field(ge=0, le=c.MAX_PYLINT_SCORE)] | None = None
    coverage: Annotated[float, Field(ge=0, le=c.MAX_COVERAGE)] | None = None
    duration_s: Duration


class TestResultIn(_StrictModel):
    __test__ = False

    name: Annotated[str, Field(min_length=1, max_length=c.MAX_TEST_NAME_LENGTH)]
    outcome: TestOutcome
    duration_s: Duration


class Report(_StrictModel):
    schema_version: Literal[1]
    build: BuildIn
    tests: Annotated[list[TestResultIn], Field(max_length=c.MAX_TESTS_PER_REPORT)]
