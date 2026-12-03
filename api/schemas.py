"""Response DTOs with explicit fields (contract: api/openapi.yaml, OWASP API3)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from gatekeeper.models import BuildStatus


class _Response(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Health(_Response):
    status: Literal["ok"]


class IngestResult(_Response):
    build_id: str
    created: bool


class TestCounts(_Response):
    __test__ = False

    passed: int
    failed: int
    error: int
    skipped: int


class Build(_Response):
    id: str
    change_id: str
    patchset: int
    commit_sha: str
    status: BuildStatus
    pylint_score: float | None
    coverage: float | None
    duration_s: float
    created_at: datetime
    tests: TestCounts


class ChangeSummary(_Response):
    change_id: str
    build_count: int
    latest_build: Build


class ChangePage(_Response):
    items: list[ChangeSummary]
    next_cursor: str | None


class ChangeBuilds(_Response):
    change_id: str
    items: list[Build]


class FlakyTest(_Response):
    test_name: str
    commit_sha: str
    change_id: str
    passes: int
    failures: int
    last_seen: datetime


class FlakyTests(_Response):
    window_days: int
    items: list[FlakyTest]
