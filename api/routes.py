"""HTTP handlers: validation and mapping only (business rules live in SQL / models)."""

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import ValidationError

from api import repository
from api.config import ApiSettings
from api.cursor import CursorError, decode_cursor, encode_cursor
from api.db import Database
from api.errors import ApiProblem
from api.observability import client_ip
from api.schemas import ChangeBuilds, ChangePage, FlakyTests, Health, IngestResult
from api.security import get_settings, read_signed_body, require_forward_token
from gatekeeper.constants import CHANGE_ID_PATTERN
from gatekeeper.models import Report

logger = logging.getLogger("gatekeeper.api")

health_router = APIRouter()
v1 = APIRouter(prefix="/v1", dependencies=[Depends(require_forward_token)])

Settings = Annotated[ApiSettings, Depends(get_settings)]


def get_database(request: Request) -> Database:
    database: Database = request.app.state.database
    return database


DB = Annotated[Database, Depends(get_database)]


@health_router.get("/healthz", response_model=Health)
def healthz() -> Health:
    return Health(status="ok")


@v1.post("/reports", response_model=IngestResult, status_code=201)
async def ingest_report(
    request: Request, response: Response, settings: Settings, database: DB
) -> IngestResult:
    body = await read_signed_body(request)
    try:
        report = Report.model_validate_json(body)
    except ValidationError as exc:
        if any(err["type"] == "json_invalid" for err in exc.errors()):
            raise ApiProblem(400, "invalid-json", "The body is not valid JSON.") from exc
        raise _validation_problem(exc) from exc
    if len(report.tests) > settings.max_tests_per_report:
        raise ApiProblem(422, "too-many-tests", f"At most {settings.max_tests_per_report} tests per report.")

    def store() -> tuple[int, bool]:
        with database.connection() as conn:
            return repository.insert_report(conn, report)

    build_id, created = await run_in_threadpool(store)
    if not created:
        response.status_code = 200
    logger.info(
        "report_ingested",
        extra={
            "build_id": build_id,
            "external_id": report.build.external_id,
            "change_id": report.build.change_id,
            "tests": len(report.tests),
            "build_created": created,
            "client_ip": client_ip(request),
        },
    )
    return IngestResult(build_id=str(build_id), created=created)


def _validation_problem(exc: ValidationError) -> ApiProblem:
    errors = [{"loc": list(err["loc"]), "msg": err["msg"], "type": err["type"]} for err in exc.errors()]
    return ApiProblem(
        422, "validation-error", "The report does not match the API contract.", extra={"errors": errors}
    )


@v1.get("/changes", response_model=ChangePage)
def list_changes(
    database: DB,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> ChangePage:
    try:
        decoded = decode_cursor(cursor) if cursor else None
    except CursorError as exc:
        raise ApiProblem(400, "invalid-cursor", "The cursor is not valid.") from exc
    with database.connection() as conn:
        items, next_cursor = repository.list_changes(conn, limit, decoded)
    return ChangePage(items=items, next_cursor=encode_cursor(next_cursor) if next_cursor else None)


@v1.get("/changes/{change_id}/builds", response_model=ChangeBuilds)
def list_change_builds(
    database: DB,
    change_id: Annotated[str, Path(pattern=CHANGE_ID_PATTERN)],
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ChangeBuilds:
    with database.connection() as conn:
        builds = repository.list_change_builds(conn, change_id, limit)
    if not builds:
        raise ApiProblem(404, "change-not-found", "No builds for this change.")
    return ChangeBuilds(change_id=change_id, items=builds)


@v1.get("/flaky-tests", response_model=FlakyTests)
def list_flaky_tests(
    database: DB,
    settings: Settings,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> FlakyTests:
    with database.connection() as conn:
        items = repository.list_flaky_tests(conn, settings.flaky_window_days, limit)
    return FlakyTests(window_days=settings.flaky_window_days, items=items)


@v1.post("/diagnostics/sentry-error", responses={500: {"description": "Always fails"}})
def sentry_test_error(settings: Settings) -> dict[str, Any]:
    """Milestone 6: prove that a server error reaches Sentry. Off unless DIAGNOSTICS_ENABLED=true."""
    if not settings.diagnostics_enabled:
        raise ApiProblem(404, "not-found", title="Not Found")
    raise RuntimeError("GateKeeper diagnostics: intentional test error for Sentry")
