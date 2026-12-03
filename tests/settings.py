"""Typed test-environment settings (the only place tests read env / .env.test)."""

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class TestEnvSettings(BaseSettings):
    __test__ = False

    model_config = SettingsConfigDict(env_file=".env.test", extra="ignore")

    test_database_admin_url: SecretStr | None = None
