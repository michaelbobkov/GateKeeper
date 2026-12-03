"""Uploader settings - the only place the CLI reads the environment (or ``.env``)."""

from typing import Annotated
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from gatekeeper.constants import MIN_SECRET_LENGTH

_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class UploaderSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", frozen=True)

    gatekeeper_url: str
    report_hmac_secret: Annotated[SecretStr, Field(min_length=MIN_SECRET_LENGTH)]
    upload_timeout_s: Annotated[float, Field(ge=1, le=60)] = 10.0
    upload_attempts: Annotated[int, Field(ge=1, le=5)] = 3

    @field_validator("gatekeeper_url")
    @classmethod
    def _https_only(cls, value: str) -> str:
        """Threat T15: never send a signed report over plain HTTP, except to this machine."""
        parts = urlsplit(value)
        if not parts.hostname:
            raise ValueError("GATEKEEPER_URL must be an absolute URL")
        if parts.scheme == "https" or (parts.scheme == "http" and parts.hostname in _LOCAL_HOSTS):
            return value.rstrip("/")
        raise ValueError("GATEKEEPER_URL must use https (http is allowed only for localhost)")
