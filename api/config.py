"""API settings - the only place the API reads the environment (spec: api.md §7).

Fail fast: the app does not start with missing or invalid values (OWASP A10, threat T16).
"""

from enum import StrEnum
from typing import Annotated, Self

import psycopg
from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from gatekeeper.constants import MAX_TESTS_PER_REPORT, MIN_SECRET_LENGTH

Secret = Annotated[SecretStr, Field(min_length=MIN_SECRET_LENGTH)]


class AppEnv(StrEnum):
    LOCAL = "local"
    TEST = "test"
    STAGING = "staging"
    PROD = "prod"


class ApiSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    app_env: AppEnv
    database_url: SecretStr
    report_hmac_secret: Secret
    worker_forward_token: Secret
    signature_max_age_s: Annotated[int, Field(ge=30, le=3600)] = 300
    max_report_bytes: Annotated[int, Field(ge=1024, le=10 * 1024 * 1024)] = 1_048_576
    max_tests_per_report: Annotated[int, Field(ge=1, le=MAX_TESTS_PER_REPORT)] = MAX_TESTS_PER_REPORT
    flaky_window_days: Annotated[int, Field(ge=1, le=365)] = 30
    db_connect_timeout_s: Annotated[int, Field(ge=1, le=30)] = 5
    db_statement_timeout_ms: Annotated[int, Field(ge=100, le=60_000)] = 5000
    api_docs_enabled: bool = False
    diagnostics_enabled: bool = False
    sentry_dsn: SecretStr | None = None
    sentry_traces_sample_rate: Annotated[float, Field(ge=0, le=1)] = 0.1
    log_level: Annotated[str, Field(pattern=r"^(DEBUG|INFO|WARNING|ERROR)$")] = "INFO"

    @field_validator("database_url")
    @classmethod
    def _postgres_dsn(cls, value: SecretStr) -> SecretStr:
        raw = value.get_secret_value()
        if not raw.startswith(("postgresql://", "postgres://")):
            raise ValueError("DATABASE_URL must be a postgresql:// URL")
        try:
            psycopg.conninfo.conninfo_to_dict(raw)
        except psycopg.ProgrammingError as exc:
            raise ValueError("DATABASE_URL is not a valid connection string") from exc
        return value

    @model_validator(mode="after")
    def _environment_rules(self) -> Self:
        dbname = str(
            psycopg.conninfo.conninfo_to_dict(self.database_url.get_secret_value()).get("dbname", "")
        )
        if self.app_env is AppEnv.TEST and not dbname.endswith("_test"):
            raise ValueError("APP_ENV=test requires a database whose name ends with '_test'")
        if self.app_env is AppEnv.PROD and (self.api_docs_enabled or self.diagnostics_enabled):
            raise ValueError("API docs and diagnostics must be disabled in prod")
        return self
